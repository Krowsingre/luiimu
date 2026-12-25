luiimu music packs
==================

Background music isn't in luiimu yet. This folder is where music packs will go,
next to Wallpapers and Themes. Rebuilding luiimu keeps every file in it, and the
build stops if any file would go missing.

Each pack will be a folder of its own:

  Music\Night Drive\music.json
  Music\Night Drive\day-1.ogg ... day-4.ogg
  Music\Night Drive\night-1.ogg ... night-4.ogg

Notes for making the music:
- Every layer in a set must have the same length, sample rate and channels, and
  loop seamlessly.
- 48 kHz stereo OGG, FLAC or WAV. MP3 adds a gap at the loop point.
- Layer 1 must work on its own; layers 2-4 add energy as you get busier.
- The day and night sets can have different lengths.
