# U1 Audio 2.0.0

Open **http://PRINTER_IP:8766/** on a trusted local network using your U1's numeric IPv4 address. Connect a USB Audio Class speaker and choose **Settings → Audio Out**. Select a separate microphone under **Audio In** if needed. Start at low volume.

Use **one** installation route per printer. Bespok3D users can import the signed package in Desktop. Paxx12 users can install the offline service through Firmware Config if their build includes the Audio integration. The FluidU1 overlay is for firmware builders. A standalone SSH installer is available for compatible systems without an integrated service. [Published builds and setup](https://github.com/AlphaStudioDE/U1-Audio/releases)

## Using this release

- Choose any of twelve interfaces in Settings. Pulse is the default. The PCM stream drives the visualizations. A brief network interruption now causes a gradual fade and recovery.
- Find radio stations by name, favorites, country or random selection. The suggested region can be overridden. Follow podcasts from the directory or a feed URL and resume episodes from saved progress.
- Select an equalizer preset, adjust seven bands and choose an effect. Music starts at 5% and has a separate volume setting from radio and chimes.
- Spotify requires Premium and go-librespot. YouTube Music needs the compatible runtime on the U1. Availability depends on the provider and installed firmware.
- Assign sounds to print start, completion, pause and errors. Some warnings are reported as pauses. Chimes interrupt playback, then the service attempts to resume it. A podcast set to stop at print completion stays stopped.

## Quiet mode and volume controls

Open **Settings → Quiet mode** to limit software volume to 5%. Quiet mode starts off. Turning it on uses the lower of each current setting and 5%. Quiet levels persist across restarts. Turning the mode off restores the previous daytime levels immediately, including during playback. Lower your speaker’s own volume first if needed. This setting controls digital gain. It cannot limit USB power draw or set a specific sound pressure level.

The transport controls the current source. Open the print sounds tab to adjust chimes while listening to music. Radio and podcasts share one level. Spotify and YouTube Music share another.

For FluidU1 and other clients, `GET /state` includes `version`, `quiet_mode`, `quiet_limit` and effective `volume`, `radio_volume`, `music_volume`. Send `{"action":"set","key":"quiet_mode","value":true}` to `POST /command` to enable it. Include the last seen profile in volume writes, e.g. `{"action":"set","key":"radio_volume","value":3,"quiet_mode":true}`. If the profile has changed, fetch the state again. Older clients may omit the extra field.

Radio playback leaves sample rate and channel count at the stream defaults. ALSA plughw converts the output when the USB device requires it. Print chimes use 48 kHz stereo.

## Optional print alerts

Open **Print sounds** in the web panel and choose a melody or imported WAV/MP3 for either alert. **Off** disables an alert. **Call** and **Droplets** are two new built-in sounds. Use the preview button to listen. Both alerts start off, share the chime volume and audio route, respect quiet mode and use the same interruption and resume logic as the original print sounds.

- **Reminder after 2 min on pause** starts a single 120-second countdown when an observed print pauses. A resume, cancellation, error or shutdown clears it. An explicit `print_stats.pause_reason` of `user` or `manual` suppresses it. Firmware that omits the reason cannot distinguish a manual pause from a filament stop. In that case the reminder covers every observed printing-to-paused transition.
- **Bed cooled** watches the measured bed temperature after a completed print that ran above the chosen threshold. Select 25–80 °C in 1 °C steps. The initial setting is 35 °C. With the heater target at zero, two consecutive valid readings at or below the threshold trigger one chime. Standby can follow completion. A new print, renewed heating, cancellation or error cancels the alert. This feature never changes the heater or decides whether a part can be removed.

Timers are cleared at service restart and after more than ten seconds without printer status. They do not replay events from a previous session. If a chime is already playing, the service waits and checks the conditions again.

FluidU1 clients can read `reminder`, `cooled`, `bed_threshold`, `bed_temperature`, `cooling` and `reminder_seconds` from `GET /state`. The two live values are null when unavailable or inactive. Send one JSON object per request to `POST /command`.

```json
{"action":"set","key":"reminder","value":"call"}
{"action":"set","key":"cooled","value":"drops"}
{"action":"set","key":"bed_threshold","value":38}
{"action":"preview","event":"cooled"}
```

## Fan sound comparison

Open **Settings → Fan sound comparison**. Stop playback and wait until the printer is idle. Use a quiet room with the same microphone, location, orientation and gain for both measurements. Turn on the desired fan using the printer controls and wait for a steady speed. U1 Audio reads fan data without adjusting the fans or the print.

1. Select the USB microphone under **Audio In** and press **Save reference**. The microphone opens only for an explicit measurement. The test reads 1.28 seconds of mono PCM at 16 kHz in RAM.
2. With the same fans running, press **Compare**. The first bar in each pair represents the reference and the second the new measurement. The total and band differences are in dB. A positive value means the microphone received a stronger signal. The frequency labels are the lower band edges, approximately 63, 125, 250, 500, 1000 and 2000 Hz. The last band ends at 8 kHz.
3. Use **Delete reference** to remove the saved values before changing the setup. The comparison itself does not overwrite your reference.

The service checks the microphone ID, idle state and active fan set before and after each measurement. The allowed difference is two percentage points in reported drive speed and, where available, 5% in RPM. Where RPM is missing, a matching control percentage cannot confirm the actual rotation speed. Without a running fan reporting speed the test is unavailable. A busy microphone, very weak signal, clipping or changing conditions can invalidate a test.

The result describes the combined sound reaching the microphone. Other noise, microphone gain and room acoustics affect the numbers. This experiment does not diagnose a mechanical fault. No microphone samples go to the browser or a recording file. Only a format version, microphone ID, fan speeds, total level and six band levels are stored in `fan-reference.json` in the service data directory, normally `/userdata/u1-audio/`.

For a user-initiated test send `{"action":"fan_check","op":"reference"}`, `{"action":"fan_check","op":"compare"}` or `{"action":"fan_check","op":"forget"}` to `POST /command`. Successful responses include `reference` and, on comparison, `current`. A failed measurement returns `problem`. Read the saved values via `GET /state` under `fan_reference`. Polling never opens the microphone.

## USB Audio capture

The service lists USB Audio Class capture inputs as ALSA PCM identifiers in
the `microphones` field of `GET /state`. This detects capture-only and duplex
devices after connecting them. The field is empty when no USB capture PCM
is present. An input can represent a microphone, line input, or loopback.

For local diagnostics, pass `--list-microphones` to the service script.
`--check-microphone [PCM]` opens a detected input, reads a short mono PCM sample
in memory, and reports the number of frames read. By default it uses the saved input, or the first available input in Auto.
The web test returns diagnostics only. Audio samples stay in memory and are discarded.

## Custom sounds

Copy WAV or MP3 files to the top level of a USB drive. The service imports the
files when you press **Import** in FluidU1 or **Importuj z USB** in the browser.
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

FluidU1 and Voice LAB can read **GET /state**. Arrays `audio_inputs` and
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
output and suspend AutoConnect. With AutoConnect enabled, the service saves the
speaker address and attempts to reconnect at startup and after disconnects.
Version 2.0.1 bundles unmodified [Realtek firmware](realtek/README.md) for the TP-Link UB500 (2357:0604). The packaged service with `--recover-ub500` checks at startup and every five seconds for newly attached devices. It only supplies missing files in `/lib/firmware/rtl_bt` and leaves existing files in place, including after uninstall. A writable firmware directory and a kernel with btusb are required. If the controller has no valid address, the service requests one driver rebind per connection. See the system service log if a read-only filesystem prevents installation. BlueZ and BlueALSA are still required for playback.
Bottega3DLab tested the original solution on their hardware. Repeat the test
with your firmware, adapter and speaker when validating an update.

## Web panel appearance

Open **Settings** to choose the language and one of twelve interfaces. Pulse is
the default. The browser remembers its own selection. The browser measures the
latest 2048-frame stereo PCM window after software volume. The monitor uses
48 kHz stereo. Samples stay in memory. Delayed packets fade out gradually.
A stop message marks playback as idle.

Keep the adjacent `skins` directory when running from source. Distribution
builders embed the declared assets, including the Three.js license used by
the legacy Studio Session scene. Legacy scenes remain accessible by explicit
links.

## Local packages

From the repository root, run `python audio/build_local_packages.py dist`.
The output includes the unsigned Bespok3D build, the FluidU1 overlay, the
Paxx12 offline archive and its matching Firmware Config integration. Keep the
two Paxx12 files from the same build together. Firmware Config checks the
archive hash.

On Windows, run `python audio/build_paxx_user.py dist --standalone --exe` for
the standalone installer and omit `--standalone` for Paxx12. The installer
checks the version reported by the running service before reporting success.
