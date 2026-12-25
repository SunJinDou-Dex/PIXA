PIXA – From Text to Image
=========================

PIXA turns novel chapters or a list of prompts into numbered images: on your own NVIDIA graphics card or with an
online provider (ChatGPT, Gemini, OpenRouter).

Install and start
  Run Pixa-<version>-Setup.exe, then open PIXA from the start menu. Python is not needed. Windows 10/11, 64-bit.
  The setup file is not signed: if Windows SmartScreen appears, choose "More info" and "Run anyway".
  Setup loads the large parts from sunjindou.de:
  - the part for your own graphics card (PyTorch), needed for FLUX 3 and FLUX.2. NVIDIA card with 16 GB of memory
    recommended (tested on an RTX 5080 Laptop);
  - the image model FLUX 3 Klein (about 15.5 GB).
  Without an NVIDIA card choose "Online providers only". Run setup again to add or remove parts.
  FLUX 3 also needs Ollama (ollama.com) for the image descriptions; so do the steps on the Chapters tab, unless you
  choose an online provider for texts under Options.

Your data
  Settings, encrypted API keys, logs, styles.txt and models loaded by PIXA itself are in %LOCALAPPDATA%\Pixa.
  Uninstalling asks whether to delete them. Your images stay where you saved them.

Online providers
  Enter your own API key under Options. Every run costs money with the provider; PIXA shows an estimate first.

Report a problem or idea
  Options, "Report a problem or idea". You see and can change the whole text before it is sent to sunjindou.de.

Licences
  PIXA: GPL-3.0-or-later (LICENSE.txt), (c) 2026 SunJinDou, without warranty. Pillow, Python, Tcl/Tk: licenses\.
  PyTorch, diffusers and the other packages: gpu\*.dist-info. Fonts: SIL Open Font License.
  FLUX 3 Klein: This FLUX Model is licensed by Black Forest Labs Inc. under the FLUX Kommunity License. Copyright
  Black Forest Labs Inc. IN NO EVENT SHALL BLACK FOREST LABS INC. BE LIABLE FOR ANY CLAIM, DAMAGES OR OTHER LIABILITY,
  WHETHER IN AN ACTION OF CONTRACT, TORT OR OTHERWISE, ARISING FROM, OUT OF OR IN CONNECTION WITH USE OF THIS MODEL.
  Your rights to use the model come directly from Black Forest Labs; read models\flux-3-image-klein\LICENSE.md
  (https://sunjindou.de/pixa/flux3/v1/LICENSE.md) before you use it.
