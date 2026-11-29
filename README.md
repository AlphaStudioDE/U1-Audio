# U1 Audio 0.2.2

U1 Audio adds configurable print chimes and internet radio to Snapmaker U1.
Playback runs locally through a USB Audio Class speaker. The web panel provides
Radio Browser search, country browsing and favorites.

Version 0.2.2 adds USB Audio Class capture discovery and a local ALSA diagnostic. See the [capture documentation](audio/README.md#usb-audio-capture).

## Validate and build

Run the test suite with `python -m unittest discover -s audio -v`.
Build the Audio release archive for Paxx12 with `python audio/paxx_addon.py dist`.
The Paxx12 integration ZIP includes the firmware overlay, the pinned Audio
archive and the maintainer's installation instructions. Distribution through
Firmware Config becomes available once the overlay is included in a release.

Build the Bespok3D package using the upstream b3-builder CLI:
`python audio/build_bespok3d.py /path/to/b3-builder/dist/cli/main.js --out dist`.
The supplied .b3 can be imported locally through Bespok3D Desktop.

## Verification status

The release packages are verified after unpacking. An ALSA diagnostic read PCM from a USB Audio capture interface on a physical U1. Testing a separate microphone during speaker playback and installing each 0.2.2 package on hardware are pending.

Radio preserves the stream sample rate and channel count. Print chimes use 48 kHz stereo.

## Community contribution

Thanks to [ubaccu (Bottega3DLab)](https://github.com/ubaccu) for contributing [English, Italian and Polish web translations](https://github.com/ubaccu/U1-Audio/tree/contrib/multilingual-web), proposing and testing an **Audio shortcut in the Bespok3D Fluidd toolbar**, and testing U1 Audio on their own Snapmaker U1. With the Bespok3D package and a **Wetech WI-61 USB Audio Class adapter**, ubaccu confirmed internet radio playback and automatic chimes for print start, pause and completion. They also confirmed that the toolbar shortcut opened the Audio panel from Fluidd on the same printer.

We integrated the translations into the development version and extended them to USB sound import and connected-device labels. We also built on the shortcut idea with one shared add-on for local and Bespok3D Fluidd, a floating fallback when the toolbar is unavailable, and automatic shortcut restoration when a Fluidd update replaces its web files.

## Downloads

- [U1 Audio 0.2.2 packages](https://github.com/AlphaStudioDE/U1-Audio/releases/tag/v0.2.2)
- [Paxx12 maintainer integration](https://github.com/AlphaStudioDE/U1-Audio/releases/download/v0.2.2/Paxx12-U1-Audio-0.2.2-integracja.zip)
- [Bespok3D local package](https://github.com/AlphaStudioDE/U1-Audio/releases/download/v0.2.2/u1-audio-0.2.2.b3)

USB audio playback was confirmed on a physical Snapmaker U1. Installation and
playback via each packaged distribution path still need separate hardware tests.
