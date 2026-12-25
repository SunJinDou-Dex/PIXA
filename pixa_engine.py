"""Image generation with FLUX 3 Klein, FLUX.2 [klein] 4B or an online provider, and the batch loop over prompts.txt jobs."""
from __future__ import annotations

import csv
import gc
import hashlib
import json
import os
import random
import re
import shutil
import sys
import threading
import traceback
import urllib.request
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from threading import Event
from typing import Callable

from PIL import Image, ImageOps

from pixa_chapters import ProviderError, Refused
from pixa_lang import Problem, T
from pixa_prompts import Job, build_prompt, find_ref

MODEL_ID = "black-forest-labs/FLUX.2-klein-4B"
FLUX3_DIR = "flux-3-image-klein"
FLUX3_FILES = Path(__file__).resolve().parent / "flux3_files.json"  # [name, size, SHA-256], from tools/downloads.py
FLUX3_URL = "https://sunjindou.de/pixa/flux3/v1/"  # with licence and notice, as the FLUX Kommunity License asks
FLUX3_STEPS = 16
FLUX3_DOWNLOAD_GB = 15.5
TARGET = {"16:9": (1920, 1080), "9:16": (1080, 1920)}
GEN_SIZE = {"16:9": (1920, 1088), "9:16": (1088, 1920)}  # measured: 16:9 text-only ~16 s, 2 refs ~32 s (RTX 5080 Laptop)
REF_MAX_SIDE = 1024
REF_SIZE = (1024, 1024)  # same size as "Generate 4"
MAX_FAILS = 5  # in a row: the GPU or the disk is the problem, not the image
LOG_NAME = "pixa_log.csv"
OLD_DIR = "old_images"
LOG_FIELDS = ["filename", "line_no", "prompt", "seed", "refs", "status", "time"]

GenFn = Callable[[str, list[Image.Image], tuple[int, int], int], Image.Image]
ProgressFn = Callable[[int, int, "Path | None", str], None]


@dataclass
class BatchResult:
    done: int = 0
    skipped: int = 0
    failed: int = 0
    warnings: list[str] = field(default_factory=list)


def check_gpu() -> str | None:
    try:
        import torch
    except (ImportError, OSError):  # OSError: a DLL is missing
        return T("eng.no_torch")
    if not torch.cuda.is_available():
        return T("eng.no_gpu")
    return None


def model_is_downloaded(models_dir: Path) -> bool:
    snaps = Path(models_dir) / ("models--" + MODEL_ID.replace("/", "--")) / "snapshots"
    return snaps.is_dir() and any(snaps.iterdir())


def load_pipeline(models_dir: Path):
    import torch
    from diffusers import Flux2KleinPipeline

    # Once downloaded, never contact the Hub: works offline, no silent download of a new revision.
    pipe = Flux2KleinPipeline.from_pretrained(MODEL_ID, dtype=torch.bfloat16, cache_dir=str(models_dir),
                                              local_files_only=model_is_downloaded(models_dir))
    # Text encoder stays on the CPU: encoder + transformer do not fit in 16 GB VRAM together (see make_gen_fn).
    pipe.vae.to("cuda")
    pipe.transformer.to("cuda")
    pipe.set_progress_bar_config(disable=True)
    return pipe


def make_gen_fn(pipe) -> GenFn:
    import torch

    def gen(prompt: str, refs: list[Image.Image], size: tuple[int, int], seed: int) -> Image.Image:
        width, height = size
        try:
            pipe.transformer.to("cpu")
            pipe.text_encoder.to("cuda")
            with torch.no_grad():
                emb, _ = pipe.encode_prompt(prompt=prompt, device="cuda")
        finally:  # also after an error, so the next image starts from the normal placement
            pipe.text_encoder.to("cpu")
            pipe.transformer.to("cuda")
        return pipe(image=refs or None, prompt_embeds=emb, width=width, height=height,
                    num_inference_steps=4, guidance_scale=1.0,
                    generator=torch.Generator("cuda").manual_seed(seed)).images[0]

    return gen


def flux3_is_downloaded(models_dir: Path) -> bool:
    d = Path(models_dir) / FLUX3_DIR
    need = ["modular_model_index.json", "transformer/config.json", "vae/config.json",
            "variants/fp8r/model.safetensors"]
    try:
        idx = json.loads((d / "text_encoder" / "model.safetensors.index.json").read_text(encoding="utf-8"))
        shards = set(idx["weight_map"].values())
    except (OSError, ValueError, KeyError, AttributeError):
        return False
    need += [f"text_encoder/{f}" for f in shards]
    return all((d / f).is_file() for f in need)


def download_flux3(models_dir: Path, url: str = FLUX3_URL) -> None:
    """Fetch the missing files and check them. A stopped download continues where it ended."""
    for name, size, digest in json.loads(FLUX3_FILES.read_text(encoding="utf-8")):
        path = Path(models_dir) / FLUX3_DIR / name
        if path.is_file() and path.stat().st_size == size:
            continue
        path.parent.mkdir(parents=True, exist_ok=True)
        part = path.with_name(path.name + ".part")
        have = part.stat().st_size if part.is_file() else 0
        if have < size:
            req = urllib.request.Request(url + name, headers={"Range": f"bytes={have}-"} if have else {})
            with urllib.request.urlopen(req, timeout=60) as r, open(part, "ab" if r.status == 206 else "wb") as f:
                shutil.copyfileobj(r, f, 1 << 20)
        if part.stat().st_size < size:
            raise OSError(f"{name}: connection lost")
        with open(part, "rb") as f:
            ok = hashlib.file_digest(f, "sha256").hexdigest() == digest
        if not ok:
            part.unlink()
            raise OSError(f"{name}: wrong checksum")
        os.replace(part, path)


def _patch_fp8_rowwise() -> bool:
    """torch has no rowwise _scaled_mm kernel for consumer Blackwell (sm_120): probe once, else dequantize per layer."""
    import torch

    try:
        a = torch.zeros(16, 16, device="cuda").to(torch.float8_e4m3fn)
        torch._scaled_mm(a, a.T, torch.ones(16, 1, device="cuda"), torch.ones(1, 16, device="cuda"),
                         out_dtype=torch.bfloat16)
        return False
    except RuntimeError:
        import torch.nn.functional as F
        from diffusers.quantizers.bfl import utils as bflu

        bflu.BFLFP8RLinear.forward = lambda self, x: F.linear(
            x, bflu.dequantize_fp8r(self.weight, self.weight_scale).to(self.compute_dtype), self.bias)
        return True


def load_pipeline_flux3(models_dir: Path):
    import torch
    from diffusers import BFLQuantizationConfig, ComponentsManager, Flux3Transformer2DModel, ModularPipeline

    _patch_fp8_rowwise()
    model = Path(models_dir) / FLUX3_DIR
    blocks = ModularPipeline.from_pretrained(str(model)).blocks
    blocks.sub_blocks.pop("prompt_upsampler")  # prompts come from our own Ollama captioner
    manager = ComponentsManager()
    pipe = blocks.init_pipeline(str(model), components_manager=manager)
    names = [n for n in pipe.pretrained_component_names
             if n not in ("transformer", "prompt_upsampler", "prompt_upsampler_processor")]
    pipe.load_components(names=names, pretrained_model_name_or_path=str(model),
                         dtype={"vae": torch.float32, "default": torch.bfloat16})
    transformer = Flux3Transformer2DModel.from_single_file(
        str(model / "variants" / "fp8r" / "model.safetensors"), config=str(model), subfolder="transformer",
        quantization_config=BFLQuantizationConfig(compute_dtype=torch.bfloat16), dtype=torch.bfloat16)
    pipe.update_components(transformer=transformer)
    manager.enable_auto_cpu_offload(device="cuda")
    # Measured on the RTX 5080 Laptop: without these the i2i 1920x1088 decode reserved 16.8 GiB, Windows spilled
    # VRAM into shared RAM and the image hung for minutes; with them peak reserved is 12.8 GiB and ~80 s per image.
    pipe.vae.enable_tiling()
    total = torch.cuda.mem_get_info()[1]
    torch.cuda.set_per_process_memory_fraction(max(0.5, (total - 2.5 * 2**30) / total))
    return pipe


def make_gen_fn_flux3(pipe) -> GenFn:
    import torch

    def gen(prompt: str, refs: list[Image.Image], size: tuple[int, int], seed: int) -> Image.Image:
        width, height = size
        kw = {"image": refs} if refs else {}
        return pipe(prompt=prompt, height=height, width=width, num_inference_steps=FLUX3_STEPS,
                    generator=torch.Generator().manual_seed(seed), output="images", **kw)[0]

    def offload() -> None:
        """Move the model off the GPU so Ollama gets the VRAM; the offload hooks move it back on the next run."""
        for name in ("transformer", "text_encoder", "vae"):
            part = getattr(pipe, name, None)
            if isinstance(part, torch.nn.Module):
                part.to("cpu")
        _free_vram()

    gen.offload = offload
    return gen


def load_ref_image(path: Path) -> Image.Image:
    with Image.open(path) as src:
        img = ImageOps.exif_transpose(src).copy()
    if img.mode in ("RGBA", "LA", "P"):
        img = img.convert("RGBA")
        bg = Image.new("RGB", img.size, "white")
        bg.paste(img, mask=img.getchannel("A"))
        img = bg
    img = img.convert("RGB")
    img.thumbnail((REF_MAX_SIDE, REF_MAX_SIDE), Image.LANCZOS)
    return img


def fit(img: Image.Image, target: tuple[int, int]) -> Image.Image:
    """Scale to cover target, then crop the centre."""
    tw, th = target
    if img.size == (tw, th):
        return img
    scale = max(tw / img.width, th / img.height)
    w, h = max(tw, round(img.width * scale)), max(th, round(img.height * scale))
    img = img.resize((w, h), Image.LANCZOS)
    left, top = (w - tw) // 2, (h - th) // 2
    return img.crop((left, top, left + tw, top + th))


def _free_vram() -> None:
    """Call only after the failed generation's exception has been handled, or its frames keep the tensors alive."""
    gc.collect()
    torch = sys.modules.get("torch")  # only loaded if a real pipeline ran
    if torch is not None and torch.cuda.is_available():
        torch.cuda.empty_cache()


def _failure(exc: Exception, fails: int) -> tuple[str, int]:
    """(message, failures in a row). A refused image says nothing about the next one; without a valid key or
    credit every further image would fail too."""
    if isinstance(exc, Refused):
        return str(exc), 0
    if isinstance(exc, ProviderError):
        return str(exc), MAX_FAILS + 1
    return f"{type(exc).__name__}: {exc}".splitlines()[0][:200], fails + 1


def append_error_log(path: Path, exc: BaseException) -> bool:
    """Append the traceback of an unexpected error (pythonw has no console). False if the file cannot be written."""
    try:
        with open(path, "a", encoding="utf-8") as f:
            f.write(f"--- {datetime.now().isoformat(timespec='seconds')}\n")
            f.writelines(traceback.format_exception(exc))
        return True
    except OSError:
        return False


def _write_synced(img: Image.Image, path: Path) -> None:
    with open(path, "wb") as f:
        img.save(f, format="PNG")
        f.flush()
        os.fsync(f.fileno())  # on disk before the rename, or a power loss can leave a zero-filled PNG


def read_log(out_dir: Path) -> list[dict]:
    p = Path(out_dir) / LOG_NAME
    if not p.is_file():
        return []
    data = p.read_bytes().removeprefix(b"\xef\xbb\xbf")
    lines = []
    for raw in data.splitlines():  # line by line: Excel re-saves as cp1252, PIXA then appends UTF-8
        try:
            lines.append(raw.decode("utf-8"))
        except UnicodeDecodeError:
            lines.append(raw.decode("cp1252", errors="replace"))
    return list(csv.DictReader(lines, delimiter=_log_delim(data)))


def _log_delim(data: bytes) -> str:
    head = data.split(b"\n", 1)[0]
    return ";" if b";" in head and b"," not in head else ","  # German Excel


def _log(out_dir: Path, job: Job, prompt: str, seed: int, status: str) -> None:
    p = Path(out_dir) / LOG_NAME
    new = not p.is_file()
    delim = "," if new else _log_delim(p.read_bytes())  # shortcut: reads the whole log, fine at one row per image
    with p.open("a", encoding="utf-8", newline="") as f:
        w = csv.writer(f, delimiter=delim)
        if new:
            w.writerow(LOG_FIELDS)
        refs = "; ".join(f"{r.name}:{r.look}" for r in job.refs)
        w.writerow([job.filename, job.line_no, prompt, seed, refs, status,
                    datetime.now().isoformat(timespec="seconds")])


def move_old(files: list[Path], out_dir: Path) -> None:
    """Move files into old_images/<date and time>; all or none, nothing is ever replaced."""
    files = [f for f in files if f.exists()]
    if not files:
        return
    stamp = datetime.now().strftime("%Y-%m-%d_%H-%M-%S-%f")
    folder = Path(out_dir) / OLD_DIR / stamp
    folder.mkdir(parents=True)
    moved = []
    try:
        for f in files:
            os.rename(f, folder / f.name)
            moved.append(f)
    except OSError:
        for f in moved:
            os.rename(folder / f.name, f)
        raise


def retire_images(out_dir: Path) -> None:
    """Before prompts.txt starts again at 001: the old images and their log belong to the old prompts."""
    out_dir = Path(out_dir)
    images = [f for f in out_dir.glob("*.png") if re.fullmatch(r"\d{3,}\.png", f.name)]
    move_old(images + [out_dir / LOG_NAME], out_dir)


def to_redo(jobs: list[Job], out_dir: Path, style: str) -> list[Job]:
    """Jobs whose last try failed, or whose image was made with another prompt."""
    made, last = {}, {}
    for row in read_log(out_dir):
        last[row["filename"]] = row["status"] or ""
        if row["status"] == "done":
            made[row["filename"]] = row["prompt"]
    return [j for j in jobs if (made.get(j.filename, build_prompt(j, style)) != build_prompt(j, style)
                                if (Path(out_dir) / j.filename).exists()
                                else last.get(j.filename, "").startswith("failed"))]


def run_batch(jobs: list[Job], out_dir: Path, style: str, fmt: str, gen_fn: GenFn,
              stop: Event, on_progress: ProgressFn, captioner=None, redo: bool = False) -> BatchResult:
    """redo: make every job again; an old image moves to old_images as soon as the new one is ready."""
    out_dir = Path(out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    result = BatchResult()
    try:
        made_with = {row["filename"]: row["prompt"] for row in read_log(out_dir) if row.get("status") == "done"}
    except (OSError, KeyError) as e:
        made_with = {}
        result.warnings.append(T("eng.log_read", file=LOG_NAME, error=type(e).__name__))

    def log(job, prompt, seed, status):
        try:
            _log(out_dir, job, prompt, seed, status)
        except OSError as e:  # e.g. log open in Excel; the image is saved, keep going
            result.warnings.append(T("eng.log_write", name=job.filename, file=LOG_NAME,
                                     error=f"{type(e).__name__}: {e}"))

    # shortcut: after the first run the FLUX 3 transformer may stay in VRAM, so the next run's caption phase
    # shares the GPU with Ollama (slower, still works); upgrade only if it hurts.
    captions: dict[str, str] = {}
    pending = [j for j in jobs if redo or not (out_dir / j.filename).exists()]
    before = len(pending) if captioner is not None else 0  # one bar for descriptions and images
    total = before + len(jobs)
    if before:
        done_caps = captioner([(build_prompt(j, style), [r.path for r in j.refs]) for j in pending], stop,
                              lambda i, n, msg: on_progress(i, total, None, msg))
        if done_caps is None:
            return result
        captions = {j.filename: c for j, c in zip(pending, done_caps)}

    fails = 0
    for i, job in enumerate(jobs, start=before + 1):
        if stop.is_set():
            break
        target = out_dir / job.filename
        prompt = build_prompt(job, style)
        if target.exists() and not redo:
            result.skipped += 1
            old = made_with.get(job.filename)
            if old is not None and old != prompt:
                result.warnings.append(T("eng.changed", name=job.filename, line=job.line_no))
            on_progress(i, total, target, T("eng.exists", name=job.filename))
            continue
        seed = random.randrange(2**31)
        tmp = target.with_name(target.name + ".tmp")
        msg = None
        try:
            refs = [load_ref_image(r.path) for r in job.refs]
            img = gen_fn(captions.get(job.filename, prompt), refs, GEN_SIZE[fmt], seed)
            _write_synced(fit(img, TARGET[fmt]), tmp)
            move_old([target], out_dir)
            os.replace(tmp, target)  # never leave a half-written NNN.png behind
        except Exception as e:
            tmp.unlink(missing_ok=True)
            msg, fails = _failure(e, fails)
        if msg is not None:  # outside the except block so the traceback is gone before VRAM cleanup
            _free_vram()
            result.failed += 1
            log(job, prompt, seed, "failed: " + msg)
            on_progress(i, total, None, Problem(T("eng.failed", name=job.filename, error=msg)))
            if fails >= MAX_FAILS:
                if fails == MAX_FAILS:
                    on_progress(i, total, None, Problem(T("eng.gave_up", count=fails)))
                break
            continue
        fails = 0
        result.done += 1
        log(job, prompt, seed, "done")
        on_progress(i, total, target, T("eng.done", name=job.filename))
    return result


BAD_NAME_CHARS = set('\\/:*?"<>|')


def make_variants(gen_fn: GenFn, description: str, style: str, n: int = 4,
                  size: tuple[int, int] = (1024, 1024), captioner=None) -> list[tuple[int, Image.Image]]:
    prompt = f"{description.rstrip('. ')}. {style}" if style else description
    if captioner is not None:  # one description for all n images
        caps = captioner([(prompt, [])], threading.Event(), lambda i, n, msg: None)
        if caps is None:
            return []
        prompt = caps[0]
    seeds = random.sample(range(2**31), n)
    return [(seed, gen_fn(prompt, [], size, seed)) for seed in seeds]


def check_name(name: str, look: str) -> None:
    for part in (name.strip(), look.strip()):
        if not part or ".." in part or BAD_NAME_CHARS & set(part):
            raise ValueError(T("eng.bad_name", name=repr(part)))


def save_reference(img: Image.Image, library: Path, kind: str, name: str, look: str,
                   overwrite: bool = False) -> Path:
    check_name(name, look)
    name, look = name.strip(), look.strip()
    sub = {"character": "Characters", "location": "Locations"}[kind]
    path = Path(library) / sub / name / f"{look}.png"
    if path.exists() and not overwrite:
        raise FileExistsError(str(path))
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + ".tmp")
    _write_synced(img, tmp)
    os.replace(tmp, path)
    return path


def reference_prompt(kind: str, name: str, look: str, style: str) -> str:
    """Prompt for an automatic reference: one person on a plain background, or the place without people
    (a background or a person in a reference image would show up again in every scene)."""
    look = " ".join(look.split()).rstrip(". ") or name
    if kind == "location":
        desc = f"{look}. Empty place with no people, wide establishing view, no text"
    else:
        desc = f"{look}. Single person, full body, standing, front three-quarter view, plain light grey background, no text"
    return f"{desc}. {style}" if style else desc


def make_references(entries: list, library: Path, style: str, gen_fn: GenFn, stop: Event,
                    on_progress: ProgressFn, captioner=None) -> BatchResult:
    """Make the missing reference image of every cast entry (.name, .kind, .look, optional .look_name):
    first default.png, then <look_name>.png for later looks, drawn with the default image as
    reference so the person or place stays recognisable."""
    result = BatchResult()
    look_of = lambda e: getattr(e, "look_name", "default") or "default"
    label = lambda e: e.name if look_of(e) == "default" else f"{e.name}:{look_of(e)}"
    key = lambda name: " ".join(name.split()).casefold()
    later: dict[str, set[str]] = {}
    for e in entries:
        if look_of(e) != "default":
            later.setdefault(key(e.name), set()).add(look_of(e).casefold())
    # find_ref falls back to any image; an image of a later look is no default
    is_later = lambda e, ref: ref.look.casefold() != "default" and ref.look.casefold() in later.get(key(e.name), ())

    def exists(e) -> bool:
        if look_of(e) != "default":
            return find_ref(library, e.name, look_of(e))[0] is not None
        ref = find_ref(library, e.name, None)[0]
        return ref is not None and not is_later(e, ref)

    def base(e) -> list[Path] | None:
        """[default image] for a later look, [] for a default, None when the default image is missing."""
        if look_of(e) == "default":
            return []
        ref = find_ref(library, e.name, None)[0]
        return [ref.path] if ref is not None and not is_later(e, ref) else None

    def prompt(e, paths) -> str:
        text = reference_prompt(e.kind, e.name, e.look, style)
        return f"Image 1 shows {e.name}. {text}" if paths else text

    def bad_name(e) -> str:
        """Checked before drawing: such an image could not be saved."""
        try:
            check_name(e.name, look_of(e))
            return ""
        except ValueError as ex:
            return str(ex)

    numbered = list(enumerate(entries, 1))
    # one bar for descriptions and images; step counts handled ones: the two passes visit them out of file order
    total = len(entries) + (sum(not exists(e) for e in entries) if captioner is not None else 0)
    step = fails = 0
    for group in ([x for x in numbered if look_of(x[1]) == "default"],
                  [x for x in numbered if look_of(x[1]) != "default"]):
        # bases are looked up after the defaults are drawn, so a new name gets its later looks in one run
        bases = {i: base(e) for i, e in group}
        captions: dict[int, str] = {}
        if captioner is not None:
            missing = [(i, e) for i, e in group if not exists(e)]
            new = [(i, e) for i, e in missing if bases[i] is not None and not bad_name(e)]
            if new and not stop.is_set():
                caps = captioner([(prompt(e, bases[i]), bases[i]) for i, e in new], stop,
                                 lambda i, n, msg: on_progress(step + i, total, None, msg))
                if caps is None:
                    return result
                captions = {i: c for (i, _), c in zip(new, caps)}
            step += len(missing)
        for i, e in group:
            if stop.is_set():
                break
            step += 1
            if exists(e):
                result.skipped += 1
                on_progress(step, total, None, T("eng.has_ref", name=label(e)))
                continue
            if bases[i] is None:  # drawn without it, the person or place would not be recognisable
                result.failed += 1
                on_progress(step, total, None, Problem(T("eng.no_default", name=label(e))))
                continue
            if msg := bad_name(e):
                result.failed += 1
                on_progress(step, total, None, Problem(T("eng.failed", name=label(e), error=msg)))
                continue
            msg = None
            try:
                refs = [load_ref_image(p) for p in bases[i]]
                img = gen_fn(captions.get(i) or prompt(e, bases[i]), refs, REF_SIZE, random.randrange(2**31))
                path = save_reference(img, library, e.kind, e.name, look_of(e))
            except Exception as ex:
                msg, fails = _failure(ex, fails)
            if msg is not None:  # outside the except block so the traceback is gone before VRAM cleanup
                _free_vram()
                result.failed += 1
                on_progress(step, total, None, Problem(T("eng.failed", name=label(e), error=msg)))
                if fails >= MAX_FAILS:
                    if fails == MAX_FAILS:
                        on_progress(step, total, None, Problem(T("eng.gave_up", count=fails)))
                    return result
                continue
            fails = 0
            result.done += 1
            on_progress(step, total, path, T("eng.done", name=label(e)))
    return result
