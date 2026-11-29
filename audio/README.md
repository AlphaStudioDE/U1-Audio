# U1 Audio

U1 Audio plays local chimes for print start, successful completion, pause and errors. It also plays Radio 357 and Radio Nowy Świat (Poland), FIP (France), Radio Swiss Jazz (Switzerland), and KEXP (USA). The web panel also searches Radio Browser by station name or country and stores favorites on the printer. Connect a USB Audio Class speaker to the printer. If the speaker is missing, the panel explains why playback cannot start. A second press of Preview stops that melody.

- **Paxx12 or Bespok3D**. Open **http://PRINTER_IP:8766/** in a browser on your local network. Use the printer's numeric IPv4 address. The panel is intended for a trusted local network. The touchscreen controls are included in the Fluid build.
- **Bespok3D installation**. Open the local `.b3` package in Bespok3D Desktop, select the enrolled U1, and install. This build targets Snapmaker U1 firmware 2.1.2 with the built-in USB audio driver and FFmpeg/ALSA.
- **USB installation**. Use the local firmware update menu with the Paxx12 Audio image built on the 2.1.2.159 rolling build 8d8af0d. The USB speaker can be connected when the update is finished. The printer starts the audio service automatically.

A chime temporarily interrupts radio playback, which reconnects automatically afterward. Turning the printer off stops the radio. Chime assignments, station and both volume levels are saved. The radio requires an internet connection. Some printer warnings only appear as a paused print and use the pause chime.

Install one audio package per printer. Each package starts a local service on port 8766. Neither a running PC nor a shell session is required during normal use.

Radio playback leaves sample rate and channel count at the stream defaults. ALSA plughw converts the output when the USB device requires it. Print chimes use 48 kHz stereo.

## Web panel languages

The browser panel supports English, Italian and Polish. On first visit it uses the browser language when supported, otherwise English. The language selector switches the interface immediately and remembers the choice in the browser's local storage. This affects the web panel only, not the printer touchscreen or radio station names.

## USB audio adapter

A USB Audio Class sound adapter with a 3.5 mm output can also be used with separately powered analog speakers. The Wetech WI-61 adapter was tested successfully on a Snapmaker U1 with the Bespok3D package, including radio playback and automatic print start, pause and completion chimes. Use the adapter's audio output rather than the microphone input. No changes to Klipper, Moonraker configuration or print G-code are required.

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
