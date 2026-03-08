import argparse
import sys

from media_storage_api import ms_encode, ms_decode
from integrity import HashAlgorithm

def format_size(bytes_size: int) -> str:
    units = ["B", "KB", "MB", "GB"]
    unit_index = 0
    size = float(bytes_size)
    while size >= 1024 and unit_index < 3:
        size /= 1024
        unit_index += 1
    return f"{size:.1f} {units[unit_index]}"

def encode_progress(current: int, total: int):
    if total > 0:
        print(f"\rEncoding chunk {current + 1}/{total}...", end="", flush=True)

def decode_progress(current: int, total: int):
    if total > 0:
        print(f"\rDecoding frame {current}/{total}...", end="", flush=True)
    else:
        print(f"\rDecoding frame {current}...", end="", flush=True)

def main():
    parser = argparse.ArgumentParser(description="yt-media-storage: Store files as YouTube videos.")
    subparsers = parser.add_subparsers(dest="command", required=True)
    
    # Encode Command
    encode_parser = subparsers.add_parser("encode", help="Encode a file into a video.")
    encode_parser.add_argument("-i", "--input", required=True, help="Input file path")
    encode_parser.add_argument("-o", "--output", required=True, help="Output video path (must be .mkv)")
    encode_parser.add_argument("-e", "--encrypt", action="store_true", help="[Not Implemented]")
    encode_parser.add_argument("-p", "--password", help="[Not Implemented]")
    encode_parser.add_argument("-H", "--hash", choices=["crc32", "xxhash"], default="crc32", help="Hash algorithm")
    
    # Decode Command
    decode_parser = subparsers.add_parser("decode", help="Decode a video back into a file.")
    decode_parser.add_argument("-i", "--input", required=True, help="Input video path")
    decode_parser.add_argument("-o", "--output", required=True, help="Output file path")
    decode_parser.add_argument("-p", "--password", help="[Not Implemented]")
    
    args = parser.parse_args()
    
    if hasattr(args, 'encrypt') and args.encrypt:
        print("Warning: Encryption is not implemented. Ignoring flags.")
        
    try:
        if args.command == "encode":
            print(f"Input: {args.input}\nOutput: {args.output}")
            hash_algo = HashAlgorithm.XXHash32 if args.hash == "xxhash" else HashAlgorithm.CRC32
            
            result = ms_encode(args.input, args.output, hash_algo, encode_progress)
            
            print(f"\n\nEncode complete: {format_size(result.input_size)} -> {format_size(result.output_size)}")
            print(f"Chunks: {result.total_chunks}  Packets: {result.total_packets}  Frames: {result.total_frames}")
            print(f"Written to: {args.output}")

        elif args.command == "decode":
            print(f"Input: {args.input}\nOutput: {args.output}")
            
            result = ms_decode(args.input, args.output, decode_progress)
            
            print(f"\n\nDecode complete: {format_size(result.input_size)} -> {format_size(result.output_size)}")
            print(f"Chunks: {result.total_chunks}  Packets: {result.total_packets}  Frames: {result.total_frames}")
            print(f"Written to: {args.output}")
            
    except Exception as e:
        print(f"\nError: {e}")
        sys.exit(1)

if __name__ == "__main__":
    main()