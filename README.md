# YouTube as Cloud Storage

A pure Python command-line tool that allows you to store  text documents, code scripts, or logs as a video on YouTube. By converting your binary data into a mathematically resilient video stream, you can leverage YouTube's servers as a free cloud storage drive.

This project uses:
- DCT-domain embedding (low-frequency coefficients in 8x8 blocks)
- Reed-Solomon forward error correction across striped symbols
- Per-packet checksums (CRC32 or XXHash32)

The output video is written as lossless `ffv1` in an `mkv` container so local encoding does not destroy embedded data before upload.

## Why this works

Traditional LSB/pixel hiding fails after YouTube re-encoding. This implementation instead encodes bits into robust low-frequency structure:

1. **Chunk and symbolization**
   - Input file is split into 1 MiB chunks.
   - Each chunk is split into 256-byte symbols.

2. **Striped Reed-Solomon repair**
   - Source symbols are interleaved into stripes.
   - Repair symbols are generated per stripe (`REPAIR_OVERHEAD = 1.00` by default).
   - Interleaving spreads localized damage across stripes, improving recoverability.

3. **Packetization**
   - Every symbol is stored in a packet with a binary header (magic, version, file ID, chunk index, ESI, sizes, checksum, flags).
   - Checksum algorithm can be selected at encode time: `crc32` (default) or `xxhash`.

4. **Video embedding**
   - Packets are packed into 4K grayscale frames (`3840x2160 @ 30 FPS`).
   - Data is embedded in precomputed 8x8 DCT-like basis patterns in low frequencies.
   - Decoder performs vectorized dot-product extraction and packet reassembly.

## Features

- `encode`: File -> resilient static-like video (`.mkv`)
- `decode`: Video -> original file bytes
- Automatic handling of YouTube downscaling during decode (frames are reformatted back to 4K grid before block extraction)
- Progress output for chunk/frame processing
- Works with text, code, logs, and arbitrary binary files

## Current limitations

- Encryption flags exist in CLI but are **not implemented** yet.
- Decoding succeeds only if enough packets survive to reconstruct all chunks.
- Large files can produce very large videos and long processing times.

## Requirements

- Python 3.8+
- `ffmpeg` installed and available in system PATH (required by PyAV)
- Python dependencies from `requirements.txt`

## Installation

```bash
git clone <your-repo-url>
cd "Youtube as cloud storage"
python -m pip install -r requirements.txt
```

Dependencies:
- `numpy`
- `av` (PyAV)
- `xxhash`
- `reedsolo`

## CLI usage

```bash
python main.py --help
```

### Encode

```bash
python main.py encode -i input.txt -o video.mkv
```

Options:
- `-i, --input` input file path (required)
- `-o, --output` output video path (required, use `.mkv`)
- `-H, --hash` `crc32` or `xxhash` (default: `crc32`)
- `-e, --encrypt` currently ignored (not implemented)
- `-p, --password` currently ignored (not implemented)

### Decode

```bash
python main.py decode -i downloaded_video.mp4 -o output.txt
```

Options:
- `-i, --input` input video path (required)
- `-o, --output` output file path (required)
- `-p, --password` currently ignored (not implemented)

## End-to-end workflow with YouTube

1. Encode your file:
   ```bash
   python main.py encode -i input.bin -o upload.mkv
   ```

2. Upload `upload.mkv` to YouTube.

3. Wait until higher-quality processing is complete (1080p/4K availability matters for reliable recovery).

4. Download the processed video:
   ```bash
   yt-dlp -f "bv+ba/b" https://youtu.be/YOUR_VIDEO_ID
   ```

5. Decode:
   ```bash
   python main.py decode -i downloaded_video.mp4 -o restored.bin
   ```

6. Verify integrity (optional but recommended):
   - Compare hashes of original and restored files.

## Example local round-trip (no upload)

```bash
python main.py encode -i input.txt -o local_test.mkv
python main.py decode -i local_test.mkv -o output.txt
```

Then compare `input.txt` and `output.txt`.

## How the codebase is organized

- `main.py` - CLI entrypoint (`encode`/`decode`)
- `media_storage_api.py` - orchestration pipeline for encode/decode
- `chunker.py` - chunk slicing and lazy chunk file reader
- `encoder.py` - packet construction + Reed-Solomon striping
- `decoder.py` - packet validation + erasure recovery + file assembly
- `video_encoder.py` - packet-to-frame embedding and MKV writing via PyAV
- `video_decoder.py` - frame decoding, bit extraction, packet scanning
- `dct_common.py` - precomputed embedding blocks and decoder projections
- `integrity.py` - checksum/hash utilities
- `config.py` - tunable constants (frame size, symbol size, repair overhead, etc.)

## Notes

This project is intended for experimentation, resilience testing, and learning around transform-domain data embedding and error-correcting codes in hostile compression pipelines.
