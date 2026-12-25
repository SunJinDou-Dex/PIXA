<p align="center">
  <img src="ui/pixa_256.png" alt="PIXA logo" width="130">
</p>

<h1 align="center">PIXA</h1>

<p align="center">
  <b>From Text to Image.</b><br>
  Turns novel chapters or a list of prompts into numbered images, on your own graphics card or with an online provider.
</p>

<p align="center">
  <a href="https://sunjindou.de/programme.html"><b>⬇ Download for Windows</b></a>
</p>

<p align="center">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="docs/screenshot-dark.png">
    <img src="docs/screenshot-light.png" alt="The PIXA window with the Chapters tab: folders at the top, chapter range and the three steps below" width="820">
  </picture>
</p>

## What it does

- **Chapters:** reads your chapters, lists the characters and places, draws a reference image for each and writes the image prompts.
- **Batch:** makes one image per line of `prompts.txt`. `[Name]` in a line uses the reference image, so characters and places stay recognisable.
- **On your PC:** FLUX 3 Klein or FLUX.2 klein on an NVIDIA graphics card, with [Ollama](https://ollama.com) for the texts.
- **Online, with your own API key:** Claude, ChatGPT, Gemini, Mistral or OpenRouter for texts; ChatGPT, Gemini or OpenRouter for images. PIXA shows a price estimate before every online run.
- Six image styles, a table that matches the images to the text for video editing, and "Redo failed" for single images.
- Interface and installer in 14 languages, dark and light design.

The images fit audiobooks made with [VOXA](https://github.com/SunJinDou-Dex/VOXA).

## Install

1. [Download the setup](https://sunjindou.de/programme.html), start it and choose your language.
2. Choose "Everything" or "Online providers only". The setup loads the large parts from sunjindou.de: 2 GB for the graphics card part and 15.5 GB for FLUX 3 Klein.
3. For local images with FLUX 3 and local texts, install [Ollama](https://ollama.com).

You need Windows 10 (version 1809 or newer) or Windows 11, 64-bit. Local images need an NVIDIA graphics card, 16 GB of graphics memory recommended (tested on an RTX 5080 Laptop). Administrator rights and Python are not needed.

> [!NOTE]
> The setup is not digitally signed. Windows SmartScreen may warn on the first start: click "More info", then "Run anyway".

Settings, encrypted API keys and logs are in `%LOCALAPPDATA%\Pixa`. How everything works: [manual](docs/MANUAL.md).

> [!IMPORTANT]
> Online providers charge you for every run. With an online provider your chapters, prompts and reference images are sent to that provider. Only use texts you have the rights to.

## Report a problem

Under Options, "Report a problem or idea" opens a report. You see the whole text first and can change or delete anything. Only a click on "Send" transmits it (encrypted) to the developer; the web server passes it on by e-mail and does not store it. Otherwise PIXA sends nothing to the publisher.

## Run from source

You need Windows and Python 3.14. Run `install.bat` once, then `start.bat`. `build.bat` runs the tests and creates the program and the installer (needs Inno Setup 7 and the FLUX 3 model in `models`).

## Licence

PIXA is free software under the **GNU General Public License, version 3 or later** ([LICENSE.txt](LICENSE.txt)), © 2026 SunJinDou, without any warranty. The bundled fonts are under the SIL Open Font License (`ui/fonts`). The prompts in `flux3_system_prompts.json` come from [diffusers](https://github.com/huggingface/diffusers) (Apache License 2.0).

The FLUX 3 Klein model is not part of this repository and has its own licence with limits on commercial use, the [FLUX Kommunity License](https://sunjindou.de/pixa/flux3/v1/LICENSE.md):

> This FLUX Model is licensed by Black Forest Labs Inc. under the FLUX Kommunity License. Copyright Black Forest Labs Inc. IN NO EVENT SHALL BLACK FOREST LABS INC. BE LIABLE FOR ANY CLAIM, DAMAGES OR OTHER LIABILITY, WHETHER IN AN ACTION OF CONTRACT, TORT OR OTHERWISE, ARISING FROM, OUT OF OR IN CONNECTION WITH USE OF THIS MODEL.

## Contact

Made by **SunJinDou** · [sunjindou.de](https://sunjindou.de) · info@sunjindou.de
