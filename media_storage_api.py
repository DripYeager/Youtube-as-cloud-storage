import os
import secrets
from dataclasses import dataclass
from typing import Callable, Optional

# Import our custom modules
from config import Flags
from integrity import HashAlgorithm
from chunker import FileChunkReader
from encoder import Encoder
from video_encoder import VideoEncoder
from decoder import Decoder
from video_decoder import VideoDecoder

@dataclass
class MsResult:
    input_size: int = 0
    output_size: int = 0
    total_chunks: int = 0
    total_packets: int = 0
    total_frames: int = 0

def ms_encode(input_path: str, output_path: str, hash_algo: HashAlgorithm,
              progress_callback: Optional[Callable[[int, int], None]] = None) -> MsResult:
    
    if not os.path.exists(input_path):
        raise FileNotFoundError(f"Input file not found: {input_path}")

    input_size = os.path.getsize(input_path)
    
    # Initialize the pipeline
    reader = FileChunkReader(input_path)
    num_chunks = reader.num_chunks()
    
    file_id = secrets.token_bytes(16)
    encoder = Encoder(file_id, hash_algo)
    video_encoder = VideoEncoder(output_path)

    total_packets = 0

    try:
        for i in range(num_chunks):
            if progress_callback:
                progress_callback(i, num_chunks)

            chunk_data = reader.read_chunk(i)
            is_last = (i == num_chunks - 1)
            
            # Encode data into packets
            chunk_packets, _ = encoder.encode_chunk(i, chunk_data, is_last, encrypted=False)
            total_packets += len(chunk_packets)
            
            # Write packets to video frames
            video_encoder.encode_packets(chunk_packets)

        video_encoder.finalize()
        total_frames = video_encoder.frame_index
        
    except Exception as e:
        raise RuntimeError(f"Encoding failed: {e}")

    output_size = os.path.getsize(output_path)
    return MsResult(input_size, output_size, num_chunks, total_packets, total_frames)


def ms_decode(input_path: str, output_path: str,
              progress_callback: Optional[Callable[[int, int], None]] = None) -> MsResult:
    
    if not os.path.exists(input_path):
        raise FileNotFoundError(f"Video file not found: {input_path}")

    video_size = os.path.getsize(input_path)

    decoder = Decoder()
    video_decoder = VideoDecoder(input_path)
    total_frames = video_decoder.total_frames()

    total_extracted = 0
    decoded_chunks = 0
    max_chunk_index = 0
    found_last_chunk = False
    last_chunk_index = 0

    try:
        while not video_decoder.eof:
            if progress_callback:
                # To prevent negative totals if the duration calculation failed
                tot = max(total_frames, 0)
                progress_callback(video_decoder.frame_index, tot)

            frame_packets = video_decoder.decode_next_frame()
            if not frame_packets:
                continue

            for pkt_data in frame_packets:
                total_extracted += 1
                
                # Peek at the header to find chunk indices and the LastChunk flag
                parsed = decoder.parse_packet(pkt_data)
                if parsed:
                    chunk_idx = parsed.header.chunk_index
                    if chunk_idx > max_chunk_index:
                        max_chunk_index = chunk_idx
                    if parsed.header.flags & Flags.LastChunk:
                        found_last_chunk = True
                        last_chunk_index = chunk_idx

                # Process the packet through Reed-Solomon repair
                res = decoder.process_packet(pkt_data)
                if res and res.success:
                    decoded_chunks += 1

        total_frames_read = video_decoder.frame_index

    except Exception as e:
        raise RuntimeError(f"Decoding failed: {e}")

    if total_extracted == 0:
        raise RuntimeError("Decoding failed: No valid packets found in video.")

    expected_chunks = (last_chunk_index + 1) if found_last_chunk else (max_chunk_index + 1)

    if decoded_chunks < expected_chunks:
        raise RuntimeError(f"Incomplete data: Recovered {decoded_chunks}/{expected_chunks} chunks.")

    if not decoder.write_assembled_file(output_path, expected_chunks):
        raise RuntimeError("Failed to assemble and write final file.")

    output_size = os.path.getsize(output_path)
    return MsResult(video_size, output_size, expected_chunks, total_extracted, total_frames_read)