# U1 Audio

Give your Snapmaker U1 a voice. Assign a sound to print start, finish, pause and errors, then tune into internet radio while you work. Control playback from your phone or computer and listen through the speaker connected to the printer.

[Download U1 Audio 0.3.2](https://github.com/AlphaStudioDE/U1-Audio/releases/tag/v0.3.2) · [Community update on the Snapmaker forum](https://forum.snapmaker.com/t/u1-audio-local-print-chimes-and-internet-radio-for-snapmaker-u1/44510/7)

![Native panel showing independent input and output selectors, print chimes and the live radio spectrum](screenshots/0.3.2/audio-devices.png)

## Inside the web panel

**Pick the microphone and speaker separately.** A USB microphone can also expose a headphone jack. Choose the microphone under Audio In and your actual speaker under Audio Out, or leave either on Auto. U1 Audio remembers your selection when you reconnect the device.

**Find something to play.** Search Radio Browser by station or country, save favorites, or open the dedicated Spotify and YouTube Music players. Playback uses the selected output on the U1. The music players require their respective runtime components on the printer, and Spotify requires Premium.

![Spotify and YouTube Music with search, playback controls and the YouTube Music queue](screenshots/0.3.2/music-players.png)

### Three of the twelve skins

**Waterfall** turns the measured audio spectrum into ridges that recede as the sound changes. Try a short print chime and then a radio station to see the difference.

![Waterfall spectrum showing successive frequency measurements](screenshots/0.3.2/waterfall.png)

| Studio | Light Circuit |
| --- | --- |
| ![Studio with a tuner, sampler and amplifier](screenshots/0.3.2/studio.png) | ![Light Circuit with three illuminated navigation targets](screenshots/0.3.2/circuit.png) |
| Move between instruments on a miniature studio desk. | Navigate between controls in a digital space. |

Native is the default. These screenshots come from the running demo panel with simulated devices and a test audio signal.

## Install 0.3.2

| Setup | Download |
| --- | --- |
| Standalone install from Windows | [SSH installer (.exe)](https://github.com/AlphaStudioDE/U1-Audio/releases/download/v0.3.2/U1-Audio-SSH-0.3.2-Setup.exe) |
| Existing Bespok3D installation | [Signed package for local import (.b3)](https://github.com/AlphaStudioDE/U1-Audio/releases/download/v0.3.2/u1-audio-0.3.2-signed.b3) |
| Paxx12 with Audio integrated into Firmware Config | [Offline service archive for USB](https://github.com/AlphaStudioDE/U1-Audio/releases/download/v0.3.2/u1-audio-0.3.2.tar.gz) |
| Firmware maintainers | [Fluid overlay](https://github.com/AlphaStudioDE/U1-Audio/releases/download/v0.3.2/Fluid-U1-Audio-0.3.2-overlay.tar.gz) · [Paxx12 integration](https://github.com/AlphaStudioDE/U1-Audio/releases/download/v0.3.2/Paxx12-U1-Audio-0.3.2-integracja.zip) |

For a standalone installation, enable root SSH on an idle U1, open the installer, select your printer and click **Install**. It requires mounted user storage, a writable init directory, Moonraker, Python and FFmpeg. Use the distribution package to update an integrated service. Removing the standalone service preserves settings and sounds.

Thanks to everyone who tested hardware, shared ideas and reported what happened on their own U1. Special thanks to [Bottega3DLab (ubaccu)](https://github.com/ubaccu) for the translations, Fluidd shortcut idea, Bluetooth testing and panel concept.

## Earlier Paxx desktop installers (0.3.1)

Use one of these installers on your computer if your Snapmaker U1 already
runs Paxx Extended Firmware.

| Platform | Download | How to start |
| --- | --- | --- |
| Windows 64-bit | [Setup .exe](https://github.com/AlphaStudioDE/U1-Audio/releases/download/v0.3.1/Paxx12-U1-Audio-0.3.1-Setup.exe) | Double-click the downloaded file. |
| Debian / Ubuntu x86-64 | [Debian package](https://github.com/AlphaStudioDE/U1-Audio/releases/download/v0.3.1/u1-audio-paxx-setup_0.3.1_amd64.deb) | Install the package and open **U1 Audio – Paxx Setup** from the applications menu. |
| Linux x86-64, portable | [AppImage](https://github.com/AlphaStudioDE/U1-Audio/releases/download/v0.3.1/Paxx12-U1-Audio-0.3.1-Setup-Linux-x86_64.AppImage) | Mark the file executable and open it. If FUSE is unavailable, run it with `--appimage-extract-and-run`. |
| Linux x86-64, archive | [tar.gz](https://github.com/AlphaStudioDE/U1-Audio/releases/download/v0.3.1/Paxx12-U1-Audio-0.3.1-Setup-Linux-x86_64.tar.gz) | Extract the archive and run the included executable. |

Linux builds target desktops with glibc 2.35 or later. They were built and
tested on Ubuntu 22.04.

1. Enable SSH on the printer and wait for any print to finish.
2. Start the installer. Select the discovered printer or enter its IPv4 address.
3. Confirm the printer's SSH host key on the first connection, then choose
   **Install or update**. The masked root password field defaults to
   `snapmaker` and can be changed.
4. The installer opens the Audio panel in your browser once the service responds.

The installer uses authenticated SSH internally and does not flash firmware.
**Remove** uninstalls the Audio service from the printer and keeps its sounds
and settings. Removing the desktop `.deb` uninstalls the launcher on your PC.

The Windows GUI and local discovery were tested. On Ubuntu 22.04, the
`.deb` was installed and removed, and the GUI launched from the installed
package and from the AppImage in extraction mode. The published downloads
were checked by SHA-256. Installation and startup after reboot on a physical
Paxx printer still need verification. [Successful Linux build and tests](https://github.com/AlphaStudioDE/U1-Audio/actions/runs/46305509899)

## Audio panel in 0.3.1

Choose separate USB inputs and outputs for microphone tests, radio and print chimes. The service remembers the selected endpoints when ALSA card numbers change. Bluetooth playback can switch back to the saved USB output. The browser offers twelve skins, including sound-reactive visualizations and a compact mobile layout. [Audio routing and native integration API](audio/README.md#usb-input-and-output-selection)

The output card shows the active speaker and AutoConnect setting. The radio player shows the current station, playback status and volume. The panel uses two columns on desktop and one on mobile, with larger controls, dark dialogs and icons that work offline. This update also fixes language switching and USB import messages.

![Desktop panel with simulated playback](screenshots/panel.png)

[Mobile preview](screenshots/mobile.png) · Both screenshots use simulated device and radio data.

Ideas, screenshots, translation corrections and pull requests are welcome. For layout issues, please include your device, browser and panel language.

## Bluetooth AutoConnect in 0.2.8

Open Pair Bluetooth, select a speaker, check AutoConnect and choose Connect and use. You can also enable it for the current output. U1 Audio remembers the paired speaker and checks for its A2DP output every 15 seconds between attempts. Use USB clears the saved preference, including across restarts.

Bespok3D starts a targeted recovery check for the TP-Link UB500 (2357:0604). It requires the two separately installed Realtek firmware files and permission to rebind the USB interface. A controller with a valid address is skipped.

Thanks to [ubaccu (Bottega3DLab)](https://github.com/ubaccu) for tracing the early firmware failure, developing the boot recovery and AutoConnect prototypes, and testing cold power cycles with an SL-200 speaker. The integrated implementation was tested with simulated devices. Physical validation of this release is pending.

## Fluidd shortcut recovery

U1 Audio 0.2.7 checks the active Fluidd directory every 15 seconds and restores one Audio shortcut after Bespok3D switches to a new Fluidd installation. Wait for the next check, then reload Fluidd.

If the shortcut is still missing, use the manual recovery documented by **ubaccu (Bottega3DLab)**. On the printer, resolve the active directory with `readlink -f /home/lava/fluidd` and back up its `index.html`. Check which Audio script is present in that directory. If its script tag is missing, add **one** of the following lines before `</body>`:

- Current U1 Audio, when `u1-audio-shortcut.js` exists: `<script defer src="./u1-audio-shortcut.js"></script>`
- Older manual installation, when only `u1-audio-icon.js` exists: `<script defer src="./u1-audio-icon.js"></script>`

Keep a single Audio script tag, leave other shortcuts such as Pushraker in place, and reload Fluidd. If neither Audio script exists, restart U1 Audio and check the active directory again before editing.

## Radio fixes in 0.2.4

- All five built-in presets now use the same certificate-verifying HTTP(S) relay as Radio Browser. This fixes the FFmpeg TLS certificate errors reproduced on the Snapmaker U1.
- Added support for legacy SHOUTcast `ICY 200 OK` responses and automatic MP3/AAC format detection. Radio still preserves the stream's channel count and sample rate.
- Excluded the failing Radio Browser endpoints for **100 NU-DISCO CENTRAL RADIO** (HTTP 404), **100 Hip Hop and RNB FM (Official)** (HTTP 504) and **BH FM 102.1 MHz** (timeout). The filters match the specific station and URL, so a corrected stream can appear again.

## What's new in 0.2.3

- Import WAV and MP3 from the root of a USB drive using **Import from USB**, or upload from the web panel. USB import shows the current file and progress, with **Cancel** and **OK**. Sounds are deduplicated and stored in `/userdata/u1-audio/sounds/`.
- The web panel supports all **26 locales** shared by the two Fluid GUI builds, including separate Chinese and Portuguese variants and a right-to-left layout for Hebrew.
- The same **Fluidd shortcut** add-on works for a local Fluidd web root and the Bespok3D Fluidd web root on the printer. It adds **U1 Audio** to the toolbar or shows a floating link and restores the shortcut when Fluidd replaces its web files. The Paxx12 maintainer overlay also adds **Audio** under **Firmware Config → Links**.
- Connected USB keyboards, pointing devices, touchpads and controllers can appear in the Audio panel. A supported controller can navigate, activate and go back. A USB mouse can move the panel cursor, click and scroll.
- **Pair Bluetooth**, next to **Import from USB**, adds discovery and pairing for ordinary USB Bluetooth adapters through BlueZ and sends audio to an A2DP output through BlueALSA. **Use USB** switches the output back. A self-pairing Bluetooth transmitter that presents a USB Audio Class output follows the existing USB audio path.

The web additions operate from the Audio panel and preserve the factory touchscreen interface.

## Validate and build

Run the test suite with `python -m unittest discover -s audio -v`.
Build the Audio release archive for Paxx12 with `python audio/paxx_addon.py dist`.
The Paxx12 integration ZIP includes the firmware overlay, the pinned Audio
archive and the maintainer's installation instructions. Distribution through
Firmware Config becomes available once the overlay is included in a release.

Build the Bespok3D package using the upstream b3-builder CLI:
`python audio/build_bespok3d.py /path/to/b3-builder/dist/cli/main.js --out dist`.
The supplied .b3 can be imported locally through Bespok3D Desktop.

## Verification

| Hardware or environment | Result |
| --- | --- |
| Snapmaker U1, Linux 6.1.99, Jieli USB Composite Device (`4c4a:4155`) and Nor-Tec streaming mic (`3206:1278`) | Played an 800 Hz tone through the USB speaker while capturing 38,400 frames at 48 kHz from the separate USB microphone. The captured signal contained the tone. Samples stayed in RAM. |
| ZXWMicroChip ZXW-KEYBOARD (`5566:0008`) | Detected by the U1 kernel after plugging it in. The Audio device parser classified it as a keyboard. |
| Sony DualSense (`054c:0ce6`) | Live U1 input and event-stream tests received stick and D-pad directions, Cross as activate and Circle as back. Browser focus, button activation and back were verified separately in Edge. |
| Logitech G502 | The U1 kernel reported movement on both axes, both scroll directions and five mouse buttons. Cursor, click and scroll were verified separately in Edge. The physical mouse-to-panel path still needs a combined test. |
| BDA PowerA wireless controller (`20d6:0002`) | Detected over USB, with no stick or button events observed over the cable on either U1 or Windows. |
| Fluidd 1.38.0 and 1.38.1, plus a copy of the Bespok3D Fluidd index from a physical U1 | Verified shortcut installation, restoration after replacing web files, and removal. Updating a running Bespok3D installation still needs a live test. |
| Bluetooth USB adapter and speaker | Bottega3DLab confirmed pairing and A2DP playback on a Snapmaker U1 with Bespok3D, Fluidd, BlueALSA 4.1.1, a TP-Link UB500 (USB ID `2357:0604`, `bcdDevice 2.00`) and an SL-200 speaker. The test used the BlueALSA enumeration fix and required the Realtek `rtl8761bu_fw.bin` and `rtl8761bu_config.bin` files in `/lib/firmware/rtl_bt/`. Adapter firmware is installed separately. Other adapter revisions and automatic reconnection remain unverified. |

Touchpad detection was checked with simulated input data. The 26-locale selector and Hebrew layout were checked in Edge. The new packages and the physical USB drive import still need installation and import tests on U1.

Radio preserves the stream sample rate and channel count. Print chimes use 48 kHz stereo.

## Community contribution

Thanks to [ubaccu (Bottega3DLab)](https://github.com/ubaccu) for contributing [English, Italian and Polish web translations](https://github.com/ubaccu/U1-Audio/tree/contrib/multilingual-web), proposing and testing an **Audio shortcut in the Bespok3D Fluidd toolbar**, and testing U1 Audio on their own Snapmaker U1. With the Bespok3D package and a **Wetech WI-61 USB Audio Class adapter**, ubaccu confirmed internet radio playback and automatic chimes for print start, pause and completion. They also confirmed that the toolbar shortcut opened the Audio panel from Fluidd on the same printer.

Thanks again to **ubaccu (Bottega3DLab)** for diagnosing two independent Bluetooth failures, testing the BlueALSA ObjectManager fix, identifying the missing Realtek firmware for their TP-Link UB500, and confirming pairing and playback with an SL-200 speaker on their own U1. Their technical report also documented how a Bespok3D update removed the Fluidd toolbar script references and how restoring those references brought the shortcuts back.

We integrated the translations into the development version and extended them to USB sound import and connected-device labels. We also built on the shortcut idea with one shared add-on for local and Bespok3D Fluidd, a floating fallback when the toolbar is unavailable, and automatic shortcut restoration when a Fluidd update replaces its web files.

## Downloads

- [U1 Audio 0.3.1 release](https://github.com/AlphaStudioDE/U1-Audio/releases/tag/v0.3.1)
- [Windows installer for existing Paxx firmware](https://github.com/AlphaStudioDE/U1-Audio/releases/download/v0.3.1/Paxx12-U1-Audio-0.3.1-Setup.exe)
- [Linux x86-64 installer for existing Paxx firmware](https://github.com/AlphaStudioDE/U1-Audio/releases/download/v0.3.1/Paxx12-U1-Audio-0.3.1-Setup-Linux-x86_64.tar.gz)
- [Linux Debian package (amd64)](https://github.com/AlphaStudioDE/U1-Audio/releases/download/v0.3.1/u1-audio-paxx-setup_0.3.1_amd64.deb)
- [Portable Linux AppImage (x86-64)](https://github.com/AlphaStudioDE/U1-Audio/releases/download/v0.3.1/Paxx12-U1-Audio-0.3.1-Setup-Linux-x86_64.AppImage)
- [Previous 0.2.4 release](https://github.com/AlphaStudioDE/U1-Audio/releases/tag/v0.2.4)
- [Fluid Audio overlay](https://github.com/AlphaStudioDE/U1-Audio/releases/download/v0.3.1/Fluid-U1-Audio-0.3.1-overlay.tar.gz)
- [Paxx12 maintainer integration](https://github.com/AlphaStudioDE/U1-Audio/releases/download/v0.3.1/Paxx12-U1-Audio-0.3.1-integracja.zip)
- [Bespok3D local package](https://github.com/AlphaStudioDE/U1-Audio/releases/download/v0.3.1/u1-audio-0.3.1.b3)
- [Previous 0.2.3 release](https://github.com/AlphaStudioDE/U1-Audio/releases/tag/v0.2.3)
- [Previous 0.2.2 release](https://github.com/AlphaStudioDE/U1-Audio/releases/tag/v0.2.2)
