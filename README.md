<p align="center"><img src="audio/logo.svg" width="92" alt="U1 Audio"></p>
<h1 align="center">U1 Audio</h1>
<p align="center">Print alerts, music and podcasts on your Snapmaker U1.</p>
<p align="center"><a href="https://github.com/AlphaStudioDE/U1-Audio/releases/tag/v2.0.1"><b>Stable download 2.0.1</b></a> · <a href="#installation">Installation</a> · <a href="#gallery">Gallery</a> · <a href="audio/README.md">Integration guide</a> · <a href="LICENSE">MIT</a></p>

![Pulse on a Snapmaker U1 playing Radio Eska Warszawa](screenshots/1.0.0/pulse.png)

Give each print event a sound you recognize from the next room. Put on a radio station while the printer works, or choose a podcast that fits the remaining print time. The printer handles playback through its connected speaker. Your phone or computer is the remote.

## U1 Audio 2.0.1

**TP-Link UB500** (USB ID `2357:0604`) now comes with offline setup. The service checks for the adapter at startup and after you plug it in. On supported systems it supplies the missing Realtek files without replacing your existing firmware. Open **Settings → Pair Bluetooth** to connect your speaker.

The printer needs btusb, BlueZ, dbus-next and BlueALSA with A2DP. If firmware is missing, the service needs write access to `/lib/firmware/rtl_bt`. [Firmware source and Realtek licence](audio/realtek/README.md). Thanks to **Bottega3DLab** for identifying the missing files and testing the original setup.

### Workshop controls

Enable the two new alerts in **Printer sounds** and set up **Quiet mode** or **Fan sound comparison** in **Settings**. Your existing sound assignments remain in place.

- **Quiet mode** caps all three software volume controls at 5%. Enable it in Settings for late sessions. Your daytime levels return when you switch it off. A muted channel stays muted on entry.
- **Print sounds** can be adjusted from the chimes tab while a station is playing. Short gaps in printer status updates no longer discard the preceding print state.
- **Pause reminder** plays once after two minutes if the print still needs attention. **Bed cooled** can play a different sound when the bed reaches your chosen temperature after a completed print. Both start off.
- **Fan sound comparison** in Settings lets you compare the same fans with your own reference at a matching speed. Only summary values are stored. No microphone recording is saved.
- **Podcasts** keep the elapsed time and visualization in sync after a seek. A missing speaker leaves the next episode queued. The panel checks which episode you selected if another browser changed the queue.
- **Visualization** distinguishes a delayed sample from a real stop. The browser receives compressed panel assets. The podcast and equalizer controls now have labels for all 26 interface languages.

| Printer sounds | Quiet mode and fan comparison |
| --- | --- |
| ![Pulse showing a two-minute reminder and a 38 °C cooling threshold](screenshots/2.0.0/alerts.png) | ![Settings showing quiet mode, input and output selection and a six-band comparison](screenshots/2.0.0/devices.png) |

These screenshots show the packaged web panel with simulated devices and sample readings. [How to set up alerts and compare fan sound](audio/README.md)

Please [report a problem](https://github.com/AlphaStudioDE/U1-Audio/issues) with your firmware version, installation method, browser and steps to reproduce it.

## Installation

Choose one installation route for your printer.

If your firmware already includes U1 Audio, open **`http://PRINTER_IP:8766/`** using the printer’s numeric IPv4 address. Update through that distribution. Only one Audio service should run on the printer.

### Standalone SSH installer

| Computer | Download | Start |
| --- | --- | --- |
| Windows x64 | [Setup.exe](https://github.com/AlphaStudioDE/U1-Audio/releases/download/v2.0.1/U1-Audio-SSH-2.0.1-Setup.exe) · [Command-line ZIP](https://github.com/AlphaStudioDE/U1-Audio/releases/download/v2.0.1/U1-Audio-SSH-2.0.1-Windows-Setup.zip) | Run the installer on your PC. |
| Debian / Ubuntu x86-64 | [Debian package](https://github.com/AlphaStudioDE/U1-Audio/releases/download/v2.0.1/u1-audio-ssh-setup_2.0.1_amd64.deb) | Install the package and open **U1 Audio – SSH Setup**. |
| Linux x86-64 | [AppImage](https://github.com/AlphaStudioDE/U1-Audio/releases/download/v2.0.1/U1-Audio-SSH-2.0.1-Setup-Linux-x86_64.AppImage) · [Portable archive](https://github.com/AlphaStudioDE/U1-Audio/releases/download/v2.0.1/U1-Audio-SSH-2.0.1-Setup-Linux-x86_64.tar.gz) | Make the AppImage executable or extract the archive. |
| Mac with Apple silicon | [macOS arm64](https://github.com/AlphaStudioDE/U1-Audio/releases/download/v2.0.1/U1-Audio-SSH-2.0.1-Setup-macOS-arm64.zip) | Unzip and open the app. |
| Mac with Intel processor | [macOS x86-64](https://github.com/AlphaStudioDE/U1-Audio/releases/download/v2.0.1/U1-Audio-SSH-2.0.1-Setup-macOS-x86_64.zip) | Unzip and open the app. |

The macOS builds are not notarized by Apple. The Windows builds have no Authenticode signature. Check [SHA-256 checksums](https://github.com/AlphaStudioDE/U1-Audio/releases/download/v2.0.1/SHA256SUMS.txt) against the file you downloaded. [Desktop build and launch tests](https://github.com/AlphaStudioDE/U1-Audio/actions/runs/53318543979)

1. Wait until printing finishes. Enable root SSH on the U1 and connect your computer to the same trusted network.
2. Select your printer or enter its IPv4 address. Verify the SSH host key on first connection. Enter the printer’s root password if you changed the default.
3. Choose **Install or update**. The installer checks the printer and opens the web panel once the service responds.
4. Connect a USB Audio Class speaker. Open **Settings**, choose **Audio Out** and preview a print sound at low volume.

The standalone installer needs Moonraker, Python, FFmpeg with ALSA, mounted user storage and a writable init directory. It does not flash firmware. **Remove** keeps settings and sounds on the U1. Uninstalling the desktop launcher only removes it from your computer. Keep port 8766 on your local network.

### Firmware packages

| Distribution | Choose this file |
| --- | --- |
| Bespok3D | [Signed .b3](https://github.com/AlphaStudioDE/U1-Audio/releases/download/v2.0.1/u1-audio-2.0.1-signed.b3) for local import in Bespok3D Desktop. [Publisher key](https://github.com/AlphaStudioDE/bespok3d-publisher). |
| Existing Paxx12 Extended Firmware | [Windows GUI](https://github.com/AlphaStudioDE/U1-Audio/releases/download/v2.0.1/Paxx12-U1-Audio-2.0.1-Setup.exe) or [Windows ZIP](https://github.com/AlphaStudioDE/U1-Audio/releases/download/v2.0.1/Paxx12-U1-Audio-2.0.1-Windows-Setup.zip) for an installation without an integrated Audio service. |
| Paxx12 with U1 Audio in Firmware Config | Copy the [offline package](https://github.com/AlphaStudioDE/U1-Audio/releases/download/v2.0.1/u1-audio-2.0.1.tar.gz) to the root of a USB drive and install via Firmware Config. |
| Firmware developers | [FluidU1 service overlay](https://github.com/AlphaStudioDE/U1-Audio/releases/download/v2.0.1/FluidU1-Audio-2.0.1-overlay.tar.gz) · [Paxx12 integration](https://github.com/AlphaStudioDE/U1-Audio/releases/download/v2.0.1/Paxx12-U1-Audio-2.0.1-integracja.zip) · [Unsigned Bespok3D development package](https://github.com/AlphaStudioDE/U1-Audio/releases/download/v2.0.1/u1-audio-2.0.1.b3) |

Firmware developers can include the FluidU1 overlay in a firmware build. The overlay cannot be flashed directly. The browser panel works independently of the touchscreen. Fluidd can open it with a toolbar shortcut.

## Listening and print notifications

| Pulse | Resonance | Black Glass |
| :---: | :---: | :---: |
| ![Pulse on a phone](screenshots/1.0.0/mobile-pulse.png) | ![Resonance on a phone](screenshots/1.0.0/mobile.png) | ![Mobile equalizer](screenshots/1.0.0/mobile-eq.png) |

### Listening

- **Radio** offers search, favorites and browsing by country. Roll the dice for five fresh stations. Use the suggested region or choose another country. Station artwork appears when available.
- **Podcasts** supports directory search, categories, RSS links, following shows, a queue, listening history, resume, playback speed and a sleep timer. You can also stop at print completion.
- **Spotify** requires Premium and go-librespot on the printer. **YouTube Music** uses public playback and requires the compatible YouTube runtime. These services depend on provider availability and firmware support. The installers do not bundle every external player.
- **Equalizer** gives you seven adjustable bands, eight presets and eight sound profiles. Music starts at 5% with its own volume setting. Applying a change can briefly interrupt playback.

| Browse podcasts | Tune the sound |
| --- | --- |
| ![Podcast directory in Analog](screenshots/1.0.0/podcasts.png) | ![Studio equalizer with Bass boost](screenshots/1.0.0/eq.png) |

### Printer sounds and devices

Assign WAV or MP3 sounds to **start, completion, pause and error**. Upload them from a browser or select **Import from USB** for files at the root of a drive. Follow progress, cancel if necessary and wait for confirmation before removing the drive. The library skips duplicates and stores files under `/userdata/u1-audio/sounds/` by default.

In **Print sounds**, pick a melody to enable either optional alert. Try **Call** for a pause and **Droplets** for cooling, or choose your own files. Set a bed threshold from 25 to 80 °C for the material you use. This only changes when you hear the alert. It does not change the heater setting or determine when a part can be removed. If the printer gives no pause reason, any pause observed during printing can trigger the reminder.

For **Settings → Fan sound comparison**, finish printing, stop playback and keep the room quiet. Select a USB microphone and save a reference with a fan already running. Later, put the same microphone in the same position, keep the same gain and fan speed, and choose **Compare**. The panel shows changes in dB. The measurement is experimental and cannot identify a fault. [Measurement details and limitations](audio/README.md#fan-sound-comparison)

Chimes take priority. Radio reconnects live, podcasts keep their position and the music players try to resume their session and queue. A podcast configured to stop at the end of a print stays stopped.

Select **Audio In** and **Audio Out** independently. Leave them on Auto or choose a specific microphone and speaker. A missing selected device stays selected until it returns. For higher-powered USB speakers use a separate power supply or a powered hub. Bluetooth output requires a compatible adapter, BlueZ, BlueALSA and any necessary adapter firmware. **Use USB** suspends AutoConnect.

![Print sound assignments in Phosphor](screenshots/1.0.0/chimes.png)

## Gallery

Switch interfaces and language in **Settings**. Pulse is the default. The browser draws from a continuous PCM stream measured on the U1. If samples stop arriving, the animation fades and recovers smoothly. The panel targets up to 30 fps and reduces rendering work on slower devices.

These are desktop and mobile-viewport captures of the web panel connected to a U1 playing live radio. Select a screenshot to inspect it at full size.

| Pulse | Black Glass | Resonance |
| --- | --- | --- |
| ![Pulse](screenshots/1.0.0/pulse.png) | ![Black Glass](screenshots/1.0.0/glass.png) | ![Resonance](screenshots/1.0.0/resonance.png) |

| Analog | Studio | Studio Tape |
| --- | --- | --- |
| ![Analog](screenshots/1.0.0/analog.png) | ![Studio](screenshots/1.0.0/studio.png) | ![Studio Tape](screenshots/1.0.0/tape.png) |

| Classic | Night Shift | Phosphor |
| --- | --- | --- |
| ![Classic](screenshots/1.0.0/classic.png) | ![Night Shift](screenshots/1.0.0/night.png) | ![Phosphor](screenshots/1.0.0/phosphor.png) |

| Kiln | Contour | Waterfall |
| --- | --- | --- |
| ![Kiln](screenshots/1.0.0/kiln.png) | ![Contour](screenshots/1.0.0/contour.png) | ![Waterfall](screenshots/1.0.0/waterfall.png) |

## Verification

The 1.0 development cycle included playback on a Snapmaker U1 with a Jieli USB device, live radio in all twelve skins and tests of the podcast feed and YouTube Music stream using decoded PCM on the printer. The podcast and YouTube tests sent decoded audio to a null output to keep the speaker quiet. Spotify interruption and resume were tested with a simulated player. An end-to-end Premium account test is still open.

Automated tests cover the four print events, both optional alerts, fan comparisons with synthetic microphone input, podcast queues, stored settings and USB routing. Earlier tests covered all 64 preset and effect combinations with FFmpeg on the U1. On a U1, simulated print states triggered both optional chimes on a Jieli USB speaker at 5%. The fan comparison captured two readings and rejected a change in fan speed. The microphone signal was weak. A real print cycle and automatic UB500 provisioning on hardware remain to be tested.

### Earlier hardware and community tests

| Hardware or environment | Result |
| --- | --- |
| Snapmaker U1, Linux 6.1.99, Jieli USB Composite Device (`4c4a:4155`) and Nor-Tec streaming mic (`3206:1278`) | Played an 800 Hz tone through the USB speaker while capturing 38,400 frames at 48 kHz from the separate USB microphone. The captured signal contained the tone. Samples stayed in RAM. |
| ZXWMicroChip ZXW-KEYBOARD (`5566:0008`) | Detected by the U1 kernel after plugging it in. The Audio device parser classified it as a keyboard. |
| Sony DualSense (`054c:0ce6`) | Live U1 input and event-stream tests received stick and D-pad directions, Cross as activate and Circle as back. Browser focus, button activation and back were verified separately in Edge. |
| Logitech G502 | The U1 kernel reported movement on both axes, both scroll directions and five mouse buttons. Cursor, click and scroll were verified separately in Edge. The physical mouse-to-panel path still needs a combined test. |
| BDA PowerA wireless controller (`20d6:0002`) | Detected over USB, with no stick or button events observed over the cable on either U1 or Windows. |
| Fluidd 1.38.0 and 1.38.1, plus a copy of the Bespok3D Fluidd index from a physical U1 | Verified shortcut installation, restoration after replacing web files, and removal. Updating a running Bespok3D installation still needs a live test. |
| Bluetooth USB adapter and speaker | Bottega3DLab confirmed pairing and A2DP playback on a Snapmaker U1 with Bespok3D, Fluidd, BlueALSA 4.1.1, a TP-Link UB500 (USB ID `2357:0604`, `bcdDevice 2.00`) and an SL-200 speaker. The test used the BlueALSA enumeration fix and required the Realtek `rtl8761bu_fw.bin` and `rtl8761bu_config.bin` files in `/lib/firmware/rtl_bt/`. Starting with 2.0.1, [UB500 firmware and the Realtek licence](audio/realtek/README.md) are included for offline installation on supported writable systems. The new installer still needs physical verification. Bottega3DLab also reported cold-start reconnection with their prototype. |

Touchpad detection was checked with simulated input data. The 26-locale selector and Hebrew layout were checked in Edge. The new packages and the physical USB drive import still need installation and import tests on U1.

Radio preserves the stream sample rate and channel count. Print chimes use 48 kHz stereo.

## Fluidd shortcut recovery

On supported installations, U1 Audio checks the active Fluidd directory every 15 seconds and restores one Audio shortcut after Bespok3D switches to a new Fluidd installation. Wait for the next check, then reload Fluidd.

If the shortcut is still missing, use the manual recovery documented by **ubaccu (Bottega3DLab)**. On the printer, resolve the active directory with `readlink -f /home/lava/fluidd` and back up its `index.html`. Check which Audio script is present in that directory. If its script tag is missing, add **one** of the following lines before `</body>`:

- Current U1 Audio, when `u1-audio-shortcut.js` exists: `<script defer src="./u1-audio-shortcut.js"></script>`
- Older manual installation, when only `u1-audio-icon.js` exists: `<script defer src="./u1-audio-icon.js"></script>`

Keep a single Audio script tag, leave other shortcuts such as Pushraker in place, and reload Fluidd. If neither Audio script exists, restart U1 Audio and check the active directory again before editing.

## Community contribution

Thanks to [ubaccu (Bottega3DLab)](https://github.com/ubaccu) for contributing [English, Italian and Polish web translations](https://github.com/ubaccu/U1-Audio/tree/contrib/multilingual-web), proposing and testing an **Audio shortcut in the Bespok3D Fluidd toolbar**, and testing U1 Audio on their own Snapmaker U1. With the Bespok3D package and a **Wetech WI-61 USB Audio Class adapter**, ubaccu confirmed internet radio playback and automatic chimes for print start, pause and completion. They also confirmed that the toolbar shortcut opened the Audio panel from Fluidd on the same printer.

Bottega3DLab also tested the BlueALSA ObjectManager fix, identified missing Realtek firmware for the TP-Link UB500, and confirmed pairing and playback with an SL-200 speaker. Their technical report also documented how a Bespok3D update removed the Fluidd toolbar script references and how restoring those references brought the shortcuts back.

We integrated the translations into the panel and extended them to USB sound import and connected-device labels. We also built on the shortcut idea with one shared add-on for local and Bespok3D Fluidd, a floating fallback when the toolbar is unavailable, and automatic shortcut restoration when a Fluidd update replaces its web files.

Thanks to everyone who tested a build, reported a problem or suggested a better way to use the panel. Special thanks to Bottega3DLab for the UB500 boot and AutoConnect work and their UI concept. [Project discussion on Snapmaker Forum](https://forum.snapmaker.com/t/u1-audio-local-print-chimes-and-internet-radio-for-snapmaker-u1/44510)

## Development

Run `python -m unittest discover -s audio -v` from the repository root. The DSP test uses FFmpeg from PATH or imageio-ffmpeg. The optional `python audio/verify_skin_panel.py` test uses Playwright and Microsoft Edge. Build local packages with `python audio/build_local_packages.py dist`. See [integration notes](audio/README.md) for audio endpoints and firmware details.

[Release history](https://github.com/AlphaStudioDE/U1-Audio/releases) · [MIT license](LICENSE)
