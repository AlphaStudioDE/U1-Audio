# U1 Audio

U1 Audio plays local chimes for print start, successful completion, pause and errors. It also plays Radio 357 and Radio Nowy Świat (Poland), FIP (France), Radio Swiss Jazz (Switzerland), and KEXP (USA). The web panel also searches Radio Browser by station name or country and stores favorites on the printer. Connect a USB Audio Class speaker to the printer. If the speaker is missing, the panel explains why playback cannot start. A second press of Preview stops that melody.

- **Paxx12 or Bespok3D**. Open **http://PRINTER_IP:8766/** in a browser on your local network. Use the printer's numeric IPv4 address. The panel is intended for a trusted local network. The touchscreen controls are included in the Fluid build.
- **Bespok3D installation**. Open the local `.b3` package in Bespok3D Desktop, select the enrolled U1, and install. This build targets Snapmaker U1 firmware 2.1.2 with the built-in USB audio driver and FFmpeg/ALSA.
- **USB installation**. Use the local firmware update menu with the Paxx12 Audio image built on the 2.1.2.159 rolling build 8d8af0d. The USB speaker can be connected when the update is finished. The printer starts the audio service automatically.

A chime temporarily interrupts radio playback, which reconnects automatically afterward. Turning the printer off stops the radio. Chime assignments, station and both volume levels are saved. The radio requires an internet connection. Some printer warnings only appear as a paused print and use the pause chime.

Install one audio package per printer. Each package starts a local service on port 8766. Neither a running PC nor a shell session is required during normal use.

Radio playback leaves sample rate and channel count at the stream defaults. ALSA plughw converts the output when the USB device requires it. Print chimes use 48 kHz stereo.

## USB Audio capture

The service lists USB Audio Class capture inputs as ALSA PCM identifiers in
the `microphones` field of `GET /state`. This detects capture-only and duplex
devices after connecting them. The field is empty when no USB capture PCM
is present. An input can represent a microphone, line input, or loopback.

For local diagnostics, pass `--list-microphones` to the service script.
`--check-microphone [PCM]` opens a detected input, reads a short mono PCM sample
in memory, and reports the number of frames read. By default it uses the first
detected input. The service does not open microphones during normal operation,
store samples, or expose capture through HTTP.

## Custom sounds

Copy WAV or MP3 files to the top level of a USB drive. The service imports the
files when you press **Import** in Fluid or **Importuj z USB** in the browser.
The progress dialog shows the current file and can cancel the copy. Wait for the
summary and press **OK** before removing the drive. To upload from a browser,
open the Audio panel at port 8766 on a trusted local network and use **Moje dźwięki**.
Imported sounds appear in the event selectors, where you can preview and assign them.
The original files remain on the USB drive. The library uses
`/userdata/u1-audio/sounds/` in all three distributions, independently of
Bespok3D settings. Matching file content is stored once. Copies are streamed
to disk and become visible after validation. There is no fixed library or file
size cap. Imports preserve 256 MiB of free space for printer data.

## Opening Audio from each distribution

- **Paxx12**. The firmware integration adds **Audio** to the Firmware Config links.
  Open it after installing the U1 Audio archive. The link takes you to the
  Audio panel on the printer.
- **Bespok3D Desktop**. After installing **U1 Audio**, use the printer's numeric
  IPv4 address displayed in Desktop and open `http://PRINTER_IP:8766/` in a
  browser. A dynamic **Open Audio** button would need Desktop support for
  opening the declared HTTP service of the selected printer.

In the Audio panel select **Importuj z USB** to copy sounds. Wait for the
file-by-file progress and final summary. **Anuluj** stops the import, and **OK**
dismisses the summary.

## Community contributions

English, Italian and Polish web localization by ubaccu (Bottega3DLab), from commits `9a309f2` and `8778f13`. The contributor also verified radio and print chimes using a Wetech WI-61 USB audio adapter and documented the original Fluidd shortcut.

## Fluidd browser shortcut

The Bespok3D service and the U1 init script enable the same shortcut for
`/home/lava/fluidd`. For a different document root on the U1, start the
service with `--lan --fluidd-root /path/to/fluidd`. Open Fluidd by the
printer's IPv4 address over HTTP. Installations hosted on a different machine,
HTTPS, and multi-printer routing need a separately configured endpoint.

The service checks the Fluidd document root every 15 seconds. If an update
replaces the web files, it restores its script and one reference in
`index.html`. It places the link in the toolbar when found, otherwise in the
bottom right. The link appears after the Audio service responds. After stopping
the service, remove its files explicitly with
`u1-audio --fluidd-root /home/lava/fluidd --remove-fluidd-shortcut`.

## USB input and output selection

The Audio panel lists playback and capture endpoints separately. Select **Auto** to
use the first available USB device in that direction, or select a specific device.
Radio, print notifications and chime previews share the selected output. The
microphone test reads a short sample in RAM. Stop other microphone listeners
before testing if they hold the capture device exclusively.

Native Fluid and Voice LAB can read **GET /state**. Arrays `audio_inputs` and
`audio_outputs` contain `id`, `name`, `port`, `device` and the current ALSA
`pcm`. POST JSON to **/command**, for example
`{"action":"set","key":"audio_in","value":"<id from audio_inputs>"}`.
Use `audio_out` for playback or an empty string for Auto. Read
`resolved_input.pcm` immediately before capture and `output_pcm` before
playback. A null result means the selected route is unavailable.
`resolved_usb_output` reports the USB route even when Bluetooth is active.
Use `{"action":"check_input"}` to test capture without saving audio. Success
returns `device`, `frames` and `sample_rate`. If another process holds the
microphone exclusively, the service returns `busy: true` and the PCM name.
Manual USB selections persist across restarts. On disconnect they remain selected
until the device returns or the user changes the setting. Bluetooth takes
precedence for playback. **Use USB** returns to the saved USB route.

On a physical U1, Radio 357 and a chime preview used the Jieli playback endpoint
(`plughw:1,0`). During radio playback the Nor-Tec microphone (`plughw:0,0`)
returned 400 frames at 16 kHz. These checks used a temporary service instance.
Index changes, disconnect/reconnect and Bluetooth routing were regression-tested
with simulated devices.

## Bluetooth speaker output

On U1, the Bluetooth panel uses the system BlueZ service, Python `dbus-next`,
and BlueALSA with an A2DP source profile. Connect a compatible Bluetooth USB
adapter and put the speaker in pairing mode. Select **Pair Bluetooth**,
**Search**, then **Connect and use**. Select **Use USB** to restore the USB
output. Output selection is for the running service session. Pairing and
output switching were simulated, and physical adapter compatibility and
playback still need testing.


### Web panel appearance

Use the appearance selector next to the language selector. U1 Audio Native is the default.
The browser remembers its own selection. Studio Tape, Phosphor, Night Shift, Kiln,
Shortwave, Contour and Vectorscope animate the panel in the browser. Visible skins fetch the latest 2048-frame stereo PCM window from the local service.
The browser measures the waveform, levels and spectrum after software volume.
Only the monitoring output is converted to 48 kHz stereo. Samples stay in memory. Warstwy, Studio Session and
Light Circuit let you open the existing radio, chime and output controls from a scene.
The same controls also work with the navigation buttons when WebGL is unavailable.

When running directly from this source tree, keep the adjacent `skins` directory.
The distribution builders embed these assets in the installed service for offline use.
Warstwy uses interactive CSS 3D surfaces. Open each surface to operate its controls inside the board. Three.js loads only in Studio Session. Its MIT license accompanies the library.
