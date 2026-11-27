# U1 Audio 0.2.1

U1 Audio adds configurable print chimes and internet radio to Snapmaker U1.
Playback runs locally through a USB Audio Class speaker. The web panel provides
Radio Browser search, country browsing and favorites.

Source snapshot: ef7465c8cb12f1d632c8d0683eaa39c726919641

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

Eight service tests passed. The web panel was exercised with a simulated
catalogue in a browser. Both release packages were checked after unpacking.
Physical U1 installation, reboot and USB speaker playback are pending.

Radio preserves the stream sample rate and channel count. Print chimes use 48 kHz stereo.

## Downloads

- [U1 Audio 0.2.1 packages](https://github.com/AlphaStudioDE/U1-Audio/releases/tag/v0.2.1)
- [Paxx12 maintainer integration](https://github.com/AlphaStudioDE/U1-Audio/releases/download/v0.2.1/Paxx12-U1-Audio-0.2.1-integracja.zip)
- [Bespok3D local package](https://github.com/AlphaStudioDE/U1-Audio/releases/download/v0.2.1/u1-audio-0.2.1.b3)

USB audio playback was confirmed on a physical Snapmaker U1. Installation and
playback via each packaged distribution path still need separate hardware tests.
