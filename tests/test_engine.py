import csv
import json
import os
import sys
import tempfile
import unittest
from pathlib import Path
from threading import Event
from contextlib import nullcontext
from types import SimpleNamespace
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from PIL import Image

import pixa_engine

from pixa_engine import (MODEL_ID, append_error_log, fit, flux3_is_downloaded, load_pipeline, make_gen_fn,
                         make_gen_fn_flux3, make_references, make_variants,
                         read_log, reference_prompt, retire_images, run_batch, save_reference, to_redo)
from pixa_chapters import CastEntry
from pixa_prompts import build_prompt, parse_prompts
from tests.test_prompts import make_library


def fake_gen(prompt, refs, size, seed):
    return Image.new("RGB", (64, 36), "grey")


def gen_failing_on_second(prompt, refs, size, seed):
    if prompt == "b":
        raise RuntimeError("CUDA out of memory")
    return fake_gen(prompt, refs, size, seed)


class FakeModule:
    def __init__(self, device):
        self.device = device

    def to(self, device):
        self.device = device
        return self


class FakePipe:
    def __init__(self, encode_error=None):
        self.text_encoder, self.transformer = FakeModule("cpu"), FakeModule("cuda")
        self.encode_error, self.calls = encode_error, []

    def encode_prompt(self, prompt, device):
        self.calls.append(("encode", self.text_encoder.device, self.transformer.device, device))
        if self.encode_error:
            raise self.encode_error
        return "EMB", None

    def __call__(self, **kw):
        self.calls.append(("call", self.text_encoder.device, self.transformer.device, kw))
        return SimpleNamespace(images=["IMG"])


FAKE_TORCH = SimpleNamespace(
    no_grad=nullcontext,
    Generator=lambda device: SimpleNamespace(manual_seed=lambda seed: ("gen", device, seed)))


def noop(i, n, path, msg):
    pass


class EngineTests(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        tmp = Path(self._tmp.name)
        self.lib = make_library(tmp)
        self.out = tmp / "Project" / "Images"
        self.jobs3 = parse_prompts(["a", "b", "c"], self.lib)[0]

    def tearDown(self):
        self._tmp.cleanup()

    def test_generates_and_logs(self):
        r = run_batch(self.jobs3, self.out, "", "16:9", fake_gen, Event(), noop)
        assert (r.done, r.skipped, r.failed) == (3, 0, 0)
        with Image.open(self.out / "001.png") as im:
            assert im.size == (1920, 1080)
        assert len(read_log(self.out)) == 3

    def test_skips_existing(self):
        run_batch(self.jobs3, self.out, "", "16:9", fake_gen, Event(), noop)
        (self.out / "002.png").unlink()
        r = run_batch(self.jobs3, self.out, "", "16:9", fake_gen, Event(), noop)
        assert (r.done, r.skipped) == (1, 2)

    def test_failure_does_not_stop_batch(self):  # Review focus 3
        r = run_batch(self.jobs3, self.out, "", "16:9", gen_failing_on_second, Event(), noop)
        assert (r.done, r.failed) == (2, 1) and not (self.out / "002.png").exists()

    def test_gives_up_after_five_failures_in_a_row(self):
        def dead(*a):
            raise RuntimeError("CUDA error")

        jobs = parse_prompts([f"p{i}" for i in range(20)], self.lib)[0]
        msgs = []
        r = run_batch(jobs, self.out, "", "16:9", dead, Event(), lambda i, n, p, m: msgs.append(m))
        self.assertEqual((r.done, r.failed), (0, 5))
        self.assertIn("5 images in a row", msgs[-1])

    def test_redo_makes_only_failed_and_changed_and_keeps_old(self):
        run_batch(self.jobs3, self.out, "", "16:9", gen_failing_on_second, Event(), noop)
        old = (self.out / "003.png").read_bytes()
        jobs = parse_prompts(["a", "b", "new"], self.lib)[0]
        redo = to_redo(jobs, self.out, "")
        self.assertEqual([j.filename for j in redo], ["002.png", "003.png"])
        r = run_batch(redo, self.out, "", "16:9", fake_gen, Event(), noop, redo=True)
        self.assertEqual((r.done, r.skipped), (2, 0))
        self.assertEqual([p.read_bytes() for p in self.out.glob("old_images/*/*.png")], [old])
        self.assertEqual(to_redo(jobs, self.out, ""), [])

    def test_redo_after_german_excel_saved_the_log(self):
        jobs = parse_prompts(["ein grüner Baum", "b"], self.lib)[0]
        run_batch(jobs[:1], self.out, "", "16:9", fake_gen, Event(), noop)
        log = self.out / "pixa_log.csv"
        rows = list(csv.reader(log.read_text(encoding="utf-8").splitlines()))
        with log.open("w", encoding="cp1252", newline="") as f:
            csv.writer(f, delimiter=";").writerows(rows)
        self.assertEqual(to_redo(jobs, self.out, ""), [])
        run_batch(jobs, self.out, "", "16:9", lambda *a: 1 / 0, Event(), noop)
        self.assertEqual([j.filename for j in to_redo(jobs, self.out, "")], ["002.png"])

    def test_redo_failure_keeps_the_old_image(self):
        run_batch(self.jobs3[:1], self.out, "", "16:9", fake_gen, Event(), noop)
        run_batch(self.jobs3[:1], self.out, "", "16:9", lambda *a: 1 / 0, Event(), noop, redo=True)
        self.assertTrue((self.out / "001.png").exists())

    def test_retire_images(self):
        run_batch(self.jobs3, self.out, "", "16:9", fake_gen, Event(), noop)
        (self.out / "cover.png").write_bytes(b"x")
        with patch("pixa_engine.os.rename", side_effect=[None, OSError("locked"), None]) as m:
            self.assertRaises(OSError, retire_images, self.out)
        self.assertEqual(m.call_count, 3)  # the moved one goes back
        retire_images(self.out)
        self.assertEqual(sorted(p.name for p in self.out.iterdir()), ["cover.png", "old_images"])
        self.assertEqual(sorted(p.name for p in self.out.glob("old_images/*/*")),
                         ["001.png", "002.png", "003.png", "pixa_log.csv"])

    def test_one_bar_for_captions_and_images(self):
        def captioner(items, stop, progress):
            for i in range(len(items)):
                progress(i + 1, len(items), "cap")
            return ["c"] * len(items)

        seen = []
        run_batch(self.jobs3, self.out, "", "16:9", fake_gen, Event(), lambda i, n, p, m: seen.append((i, n)),
                  captioner=captioner)
        self.assertEqual(seen, [(i, 6) for i in range(1, 7)])

    def test_no_partial_file_on_crash(self):  # Review focus 4
        def partial_save(img, fp, *a, **k):  # writes bytes, then dies like a full disk
            fp.write(b"partial")
            raise OSError("disk")

        with patch("PIL.Image.Image.save", partial_save):
            r = run_batch(self.jobs3[:1], self.out, "", "16:9", fake_gen, Event(), noop)
        assert r.failed == 1
        assert list(self.out.glob("*.png")) == [] and list(self.out.glob("*.tmp")) == []

    def test_png_is_synced_before_rename(self):  # power loss must not leave a zero-filled NNN.png
        events, real_replace = [], os.replace

        def replace(src, dst):
            events.append("replace")
            real_replace(src, dst)

        with patch("os.fsync", lambda fd: events.append("fsync")), patch("os.replace", replace):
            run_batch(self.jobs3[:1], self.out, "", "16:9", fake_gen, Event(), noop)
            save_reference(Image.new("RGB", (8, 8)), self.lib, "character", "Xuan Ling", "default")
        assert events == ["fsync", "replace"] * 2
        with Image.open(self.out / "001.png") as im:
            assert im.size == (1920, 1080)

    def test_unwritable_log_does_not_abort_batch(self):  # e.g. Excel lock
        (self.out / "pixa_log.csv").mkdir(parents=True)  # opening it for append fails
        r = run_batch(self.jobs3, self.out, "", "16:9", fake_gen, Event(), noop)
        assert r.done == 3 and r.warnings and (self.out / "003.png").exists()

    def test_cp1252_log_is_readable(self):
        self.out.mkdir(parents=True)
        (self.out / "pixa_log.csv").write_bytes(
            "filename,line_no,prompt,seed,refs,status,time\r\n001.png,1,K\xe4se,1,,done,t\r\n".encode("cp1252"))
        assert len(read_log(self.out)) == 1
        r = run_batch(self.jobs3, self.out, "", "16:9", fake_gen, Event(), noop)
        assert r.done == 3

    def test_semicolon_log_still_warns(self):  # German Excel re-save
        run_batch(self.jobs3, self.out, "", "16:9", fake_gen, Event(), noop)
        log = self.out / "pixa_log.csv"
        log.write_text("filename;line_no;prompt;seed;refs;status;time\n001.png;1;old prompt;1;;done;t\n",
                       encoding="utf-8")
        r = run_batch(self.jobs3, self.out, "", "16:9", fake_gen, Event(), noop)
        assert r.skipped == 3 and len(r.warnings) == 1

    def test_vram_cleanup_runs_after_exception_left_gen(self):  # Review focus 3
        seen = []
        with patch("pixa_engine._free_vram", lambda: seen.append(sys.exception())):
            run_batch(self.jobs3, self.out, "", "16:9", gen_failing_on_second, Event(), noop)
        assert seen == [None]

    def test_warns_when_prompt_changed(self):  # Review focus 5
        run_batch(self.jobs3, self.out, "", "16:9", fake_gen, Event(), noop)
        changed, _, _ = parse_prompts(["inserted", "a", "b"], self.lib)
        r = run_batch(changed, self.out, "", "16:9", fake_gen, Event(), noop)
        assert r.skipped == 3 and len(r.warnings) == 3

    def test_stop_between_images(self):
        stop = Event()
        r = run_batch(self.jobs3, self.out, "", "16:9", fake_gen, stop,
                      lambda i, n, p, msg: stop.set())
        assert r.done == 1

    def test_gen_fn_swaps_encoder_and_transformer(self):
        pipe = FakePipe()
        with patch.dict(sys.modules, {"torch": FAKE_TORCH}):
            img = make_gen_fn(pipe)("a prompt", [], (1920, 1088), 7)
        assert img == "IMG"
        (_, enc_dev, tr_dev, dev), (_, enc2, tr2, kw) = pipe.calls
        assert (enc_dev, tr_dev, dev) == ("cuda", "cpu", "cuda")
        assert (enc2, tr2) == ("cpu", "cuda")
        assert kw["prompt_embeds"] == "EMB" and "prompt" not in kw
        assert kw["num_inference_steps"] == 4 and kw["guidance_scale"] == 1.0 and kw["image"] is None
        assert (kw["width"], kw["height"]) == (1920, 1088) and kw["generator"] == ("gen", "cuda", 7)

    def test_gen_fn_restores_placement_after_error(self):
        pipe = FakePipe(encode_error=RuntimeError("CUDA out of memory"))
        with patch.dict(sys.modules, {"torch": FAKE_TORCH}):
            with self.assertRaises(RuntimeError):
                make_gen_fn(pipe)("a prompt", [], (1920, 1088), 7)
        assert (pipe.transformer.device, pipe.text_encoder.device) == ("cuda", "cpu")

    def test_load_pipeline_offline_once_downloaded(self):  # no Hub contact, no silent 16 GB re-download
        seen = []

        class FakeFlux:
            @staticmethod
            def from_pretrained(model_id, **kw):
                seen.append(kw.get("local_files_only", False))
                return SimpleNamespace(vae=FakeModule("cpu"), transformer=FakeModule("cpu"),
                                       set_progress_bar_config=lambda **k: None)

        models = Path(self._tmp.name) / "models"
        fakes = {"torch": SimpleNamespace(bfloat16="bf16"), "diffusers": SimpleNamespace(Flux2KleinPipeline=FakeFlux)}
        with patch.dict(sys.modules, fakes):
            load_pipeline(models)  # not downloaded yet: the Hub is allowed (user said yes to the download)
            (models / ("models--" + MODEL_ID.replace("/", "--")) / "snapshots" / "abc").mkdir(parents=True)
            pipe = load_pipeline(models)
        assert seen == [False, True]
        assert (pipe.vae.device, pipe.transformer.device) == ("cuda", "cuda")

    def test_download_flux3_resumes_and_checks(self):
        import functools
        import hashlib
        import http.server
        import threading

        class Handler(http.server.SimpleHTTPRequestHandler):  # with Range, as on the website
            def log_message(self, *a):
                pass

            def do_GET(self):
                data, start = Path(self.translate_path(self.path)).read_bytes(), self.headers.get("Range")
                ranges.append(start)
                if start:
                    data = data[int(start[6:-1]):]
                self.send_response(206 if start else 200)
                self.send_header("Content-Length", str(len(data)))
                self.end_headers()
                self.wfile.write(data)

        ranges = []
        with tempfile.TemporaryDirectory() as tmp:
            web, models = Path(tmp) / "web", Path(tmp) / "models"
            (web / "vae").mkdir(parents=True)
            (web / "vae" / "a.bin").write_bytes(b"0123456789")
            listing = Path(tmp) / "files.json"
            entry = ["vae/a.bin", 10, hashlib.sha256(b"0123456789").hexdigest()]
            listing.write_text(json.dumps([entry]))
            srv = http.server.ThreadingHTTPServer(("127.0.0.1", 0), functools.partial(Handler, directory=str(web)))
            threading.Thread(target=srv.serve_forever, daemon=True).start()
            url, dest = f"http://127.0.0.1:{srv.server_port}/", models / pixa_engine.FLUX3_DIR / "vae"
            try:
                with patch.object(pixa_engine, "FLUX3_FILES", listing):
                    dest.mkdir(parents=True)
                    (dest / "a.bin.part").write_bytes(b"0123")
                    pixa_engine.download_flux3(models, url)
                    self.assertEqual((dest / "a.bin").read_bytes(), b"0123456789")
                    pixa_engine.download_flux3(models, url)  # complete: no request
                    self.assertEqual(ranges, ["bytes=4-"])
                    (dest / "a.bin").unlink()
                    listing.write_text(json.dumps([entry[:2] + ["0" * 64]]))
                    with self.assertRaisesRegex(OSError, "checksum"):
                        pixa_engine.download_flux3(models, url)
                    self.assertEqual(list(dest.iterdir()), [])
            finally:
                srv.shutdown()
                srv.server_close()

    def test_flux3_is_downloaded(self):
        d = Path(self._tmp.name) / "models" / "flux-3-image-klein"
        self.assertFalse(flux3_is_downloaded(d.parent))
        files = ["modular_model_index.json", "transformer/config.json", "vae/config.json",
                 "variants/fp8r/model.safetensors", "text_encoder/a.safetensors", "text_encoder/b.safetensors"]
        for f in files:
            (d / f).parent.mkdir(parents=True, exist_ok=True)
            (d / f).write_text("x")
        idx = {"weight_map": {"w1": "a.safetensors", "w2": "b.safetensors", "w3": "a.safetensors"}}
        (d / "text_encoder" / "model.safetensors.index.json").write_text(json.dumps(idx))
        self.assertTrue(flux3_is_downloaded(d.parent))
        (d / "text_encoder" / "b.safetensors").unlink()
        self.assertFalse(flux3_is_downloaded(d.parent))

    def test_flux3_gen_fn_arguments(self):
        calls = []

        class Pipe3:
            def __call__(self, **kw):
                calls.append(kw)
                return [Image.new("RGB", (8, 8))]

        fake = SimpleNamespace(Generator=lambda *a: SimpleNamespace(manual_seed=lambda seed: ("gen", seed)))
        with patch.dict(sys.modules, {"torch": fake}):
            gen = make_gen_fn_flux3(Pipe3())
            gen("cap", [], (1920, 1088), 7)
            gen("cap", [Image.new("RGB", (4, 4))], (1088, 1920), 8)
        assert calls[0]["height"] == 1088 and calls[0]["width"] == 1920 and "image" not in calls[0]
        assert calls[0]["num_inference_steps"] == 16 and calls[0]["output"] == "images"
        assert calls[0]["generator"] == ("gen", 7) and calls[0]["prompt"] == "cap"
        assert isinstance(calls[1]["image"], list) and calls[1]["height"] == 1920

    def test_flux3_offload_moves_components_to_cpu(self):
        class Module:
            def __init__(self):
                self.moves = []

            def to(self, device):
                self.moves.append(device)

        class Pipe3:
            transformer, text_encoder, vae = Module(), Module(), Module()
            extra = "not a module"

        fake = SimpleNamespace(nn=SimpleNamespace(Module=Module), cuda=SimpleNamespace(is_available=lambda: False))
        with patch.dict(sys.modules, {"torch": fake}):
            pipe = Pipe3()
            make_gen_fn_flux3(pipe).offload()
        assert [m.moves for m in (pipe.transformer, pipe.text_encoder, pipe.vae)] == [["cpu"]] * 3

    def test_error_log_appends_tracebacks(self):  # pythonw has no console: unexpected errors go to a file
        log = Path(self._tmp.name) / "pixa_error.log"
        for word in ("first", "second"):
            try:
                raise ValueError(word)
            except ValueError as e:
                assert append_error_log(log, e)
        text = log.read_text(encoding="utf-8")
        assert text.count("Traceback (most recent call last)") == 2
        assert "ValueError: first" in text and "ValueError: second" in text
        assert not append_error_log(Path(self._tmp.name) / "missing" / "x.log", ValueError("x"))

    def test_fit_portrait(self):
        assert fit(Image.new("RGB", (1088, 1920)), (1080, 1920)).size == (1080, 1920)

    def test_variants_have_distinct_seeds(self):
        v = make_variants(fake_gen, "old man in grey robe", "", n=4)
        assert len(v) == 4 and len({s for s, _ in v}) == 4

    def test_save_reference_paths_and_no_overwrite(self):
        p = save_reference(Image.new("RGB", (8, 8)), self.lib, "character", "Xuan Ling", "default")
        assert p == self.lib / "Characters" / "Xuan Ling" / "default.png"
        with self.assertRaises(FileExistsError):
            save_reference(Image.new("RGB", (8, 8)), self.lib, "character", "Xuan Ling", "default")

    def test_save_reference_rejects_bad_names(self):
        with self.assertRaises(ValueError):
            save_reference(Image.new("RGB", (8, 8)), self.lib, "location", "..\\evil", "x")


    def test_reference_prompt(self):
        p = reference_prompt("character", "Su Wu", "young man, short black hair.", "manhwa style")
        self.assertTrue(p.startswith("young man, short black hair."))
        self.assertIn("plain light grey background", p)
        self.assertTrue(p.endswith("manhwa style"))
        self.assertIn("no people", reference_prompt("location", "Hut", "wooden hut", ""))
        self.assertTrue(reference_prompt("character", "Chen Xin", "", "").startswith("Chen Xin."))

    def test_make_references(self):
        prompts = []

        def gen(prompt, refs, size, seed):
            prompts.append((prompt, refs, size))
            return Image.new("RGB", size, "grey")

        entries = [CastEntry("Gu Tian", "character", "has one"),  # reference exists -> skipped
                   CastEntry("New Guy", "character", "red hair"),
                   CastEntry("Bad:Name", "character", "x"),  # invalid folder name -> failed, run goes on
                   CastEntry("Old Hut", "location", "wooden hut"),
                   CastEntry("new guy", "character", "duplicate")]  # made by the line above -> skipped
        seen = []
        res = make_references(entries, self.lib, "STYLE", gen, Event(), lambda i, n, path, msg: seen.append(msg))
        self.assertEqual((res.done, res.skipped, res.failed), (2, 2, 1))
        self.assertTrue((self.lib / "Characters" / "New Guy" / "default.png").is_file())
        self.assertTrue((self.lib / "Locations" / "Old Hut" / "default.png").is_file())
        self.assertEqual(len(prompts), 2)  # an image that could not be saved is not drawn
        self.assertTrue(all(p.endswith("STYLE") and refs == [] and size == (1024, 1024) for p, refs, size in prompts))
        self.assertEqual(len(seen), 5)

    def test_make_references_makes_missing_phase_images(self):
        calls, reqs = [], []

        def gen(prompt, refs, size, seed):
            calls.append((prompt, len(refs)))
            return Image.new("RGB", size, "grey")

        def captioner(items, stop, progress):
            reqs.append([(t, [Path(p).parent.name + "/" + Path(p).name for p in paths]) for t, paths in items])
            return ["CAP " + t for t, _ in items]

        entries = [CastEntry("Gu Tian", "character", "band robe", "robe_band2", 5),  # exists -> skipped
                   CastEntry("Gu Tian", "character", "fur coat", "winter", 40),
                   CastEntry("New Guy", "character", "scar", "scarred", 9),  # before its default line
                   CastEntry("New Guy", "character", "red hair"),
                   CastEntry("Shelter", "location", "rubble", "ruined", 7)]
        seen, steps = [], []

        def progress(i, n, path, msg):
            seen.append(msg)
            steps.append(i)

        res = make_references(entries, self.lib, "STYLE", gen, Event(), progress, captioner=captioner)
        self.assertEqual((res.done, res.skipped, res.failed), (4, 1, 0))
        for f in ("Characters/Gu Tian/winter.png", "Characters/New Guy/default.png",
                  "Characters/New Guy/scarred.png", "Locations/Shelter/ruined.png"):
            self.assertTrue((self.lib / f).is_file(), f)
        # defaults first; later looks are drawn from the default image so they stay recognisable
        self.assertEqual([[paths for _, paths in r] for r in reqs],
                         [[[]], [["Gu Tian/default.png"], ["New Guy/default.png"], ["Shelter/default.png"]]])
        self.assertTrue(reqs[1][0][0].startswith("Image 1 shows Gu Tian. fur coat"))
        self.assertEqual([n for _, n in calls], [0, 1, 1, 1])
        self.assertTrue(all(p.startswith("CAP ") for p, _ in calls))
        self.assertEqual(len(seen), 5)
        self.assertIn("Gu Tian:winter done", seen)
        self.assertEqual(steps, sorted(steps))  # one bar: never backwards
        self.assertEqual(steps[-1], 9)  # 4 descriptions + 5 entries

    def test_make_references_redraws_missing_default_next_to_later_look(self):
        (self.lib / "Characters" / "Gu Tian" / "default.png").unlink()  # robe_band2.png is still there
        calls = []

        def gen(prompt, refs, size, seed):
            calls.append(len(refs))
            return Image.new("RGB", size, "grey")

        entries = [CastEntry("Gu Tian", "character", "plain robe"),
                   CastEntry("Gu Tian", "character", "band robe", "robe_band2", 5),
                   CastEntry("Gu Tian", "character", "fur", "winter", 40),
                   CastEntry("Song Meifeng", "character", "x")]  # hand-made a.png, no default: still skipped
        res = make_references(entries, self.lib, "", gen, Event(), lambda *a: None)
        self.assertTrue((self.lib / "Characters" / "Gu Tian" / "default.png").is_file())
        self.assertEqual((res.done, res.skipped, res.failed), (2, 2, 0))
        self.assertEqual(calls, [0, 1])

    def test_make_references_later_look_waits_for_its_default(self):
        msgs = []

        def gen(prompt, refs, size, seed):
            if not refs:
                raise RuntimeError("CUDA out of memory")
            return Image.new("RGB", size, "grey")

        entries = [CastEntry("New Guy", "character", "red hair"), CastEntry("New Guy", "character", "scar", "scarred", 9)]
        res = make_references(entries, self.lib, "", gen, Event(), lambda i, n, path, msg: msgs.append(msg))
        self.assertEqual((res.done, res.failed), (0, 2))
        self.assertFalse((self.lib / "Characters" / "New Guy" / "scarred.png").exists())
        self.assertIn("default image missing", msgs[-1])

    def test_make_references_stops(self):
        stop = Event()
        entries = [CastEntry("A1", "character", "a"), CastEntry("B1", "character", "b")]
        res = make_references(entries, self.lib, "", fake_gen, stop, lambda *a: stop.set())
        self.assertEqual(res.done, 1)
        self.assertFalse((self.lib / "Characters" / "B1").exists())

    def test_batch_captions_only_missing_images_then_renders_captions(self):
        run_batch(self.jobs3, self.out, "", "16:9", fake_gen, Event(), noop)
        (self.out / "001.png").unlink()
        (self.out / "003.png").unlink()
        (self.out / "pixa_log.csv").unlink()
        reqs, prompts = [], []

        def captioner(r, stop, progress):
            reqs.append(r)
            return ["CAP " + t for t, _ in r]

        def gen(prompt, refs, size, seed):
            prompts.append(prompt)
            return fake_gen(prompt, refs, size, seed)

        res = run_batch(self.jobs3, self.out, "", "16:9", gen, Event(), noop, captioner)
        self.assertEqual(reqs, [[("a", []), ("c", [])]])
        self.assertEqual(prompts, ["CAP a", "CAP c"])
        self.assertEqual(res.done, 2)
        self.assertEqual([r["prompt"] for r in read_log(self.out)], ["a", "c"])

    def test_batch_caption_phase_stopped(self):
        calls = []
        res = run_batch(self.jobs3, self.out, "", "16:9", lambda *a: calls.append(a), Event(), noop,
                        lambda r, stop, progress: None)
        self.assertEqual(calls, [])
        self.assertEqual((res.done, res.failed), (0, 0))
        self.assertEqual(list(self.out.glob("*.png")), [])

    def test_batch_without_captioner_unchanged(self):
        prompts = []
        run_batch(self.jobs3, self.out, "S", "16:9", lambda p, *a: prompts.append(p) or fake_gen(p, *a), Event(), noop)
        self.assertEqual(prompts, [build_prompt(j, "S") for j in self.jobs3])

    def test_references_caption_only_missing(self):
        entries = [CastEntry("Gu Tian", "character", "has one"), CastEntry("New Guy", "character", "red hair"),
                   CastEntry("Old Hut", "location", "wooden hut")]
        reqs, prompts = [], []

        def captioner(r, stop, progress):
            reqs.append(r)
            return ["CAP" + str(i) for i in range(len(r))]

        def gen(prompt, refs, size, seed):
            prompts.append(prompt)
            return Image.new("RGB", size, "grey")

        res = make_references(entries, self.lib, "S", gen, Event(), noop, captioner)
        self.assertEqual(res.done, 2)
        self.assertEqual(reqs, [[(reference_prompt("character", "New Guy", "red hair", "S"), []),
                                 (reference_prompt("location", "Old Hut", "wooden hut", "S"), [])]])
        self.assertEqual(prompts, ["CAP0", "CAP1"])

    def test_variants_one_caption_four_images(self):
        reqs, calls = [], []

        def captioner(r, stop, progress):
            reqs.append(r)
            return ["CAPTION"]

        def gen(prompt, refs, size, seed):
            calls.append((prompt, seed))
            return fake_gen(prompt, refs, size, seed)

        v = make_variants(gen, "old man", "S", n=4, captioner=captioner)
        self.assertEqual(reqs, [[("old man. S", [])]])
        self.assertEqual({p for p, _ in calls}, {"CAPTION"})
        self.assertEqual(len({s for _, s in calls}), 4)
        self.assertEqual(len(v), 4)


if __name__ == "__main__":
    unittest.main()
