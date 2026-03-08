import numpy as np
import av
from dataclasses import dataclass
from typing import List

# Import from our previously created modules
from config import (
    FRAME_WIDTH, FRAME_HEIGHT, FRAME_FPS, VIDEO_CODEC, BITS_PER_BLOCK,
    HEADER_SIZE_V2, SYMBOL_SIZE_BYTES, FrameLayout
)
from dct_common import PRECOMPUTED_BLOCKS

@dataclass
class Packet:
    bytes: bytes

def compute_frame_layout() -> FrameLayout:
    blocks_per_row = FRAME_WIDTH // 8
    blocks_per_col = FRAME_HEIGHT // 8
    total_blocks = blocks_per_row * blocks_per_col
    bits_per_frame = total_blocks * BITS_PER_BLOCK
    bytes_per_frame = bits_per_frame // 8
    
    return FrameLayout(
        frame_width=FRAME_WIDTH, frame_height=FRAME_HEIGHT,
        blocks_per_row=blocks_per_row, blocks_per_col=blocks_per_col,
        total_blocks=total_blocks, bits_per_frame=bits_per_frame,
        bytes_per_frame=bytes_per_frame
    )

class VideoEncoder:
    def __init__(self, output_path: str):
        self.output_path = output_path
        self.layout = compute_frame_layout()
        self.frame_index = 0
        self.finalized = False
        self.frame_data_buffer = bytearray()
        
        self.container = av.open(output_path, mode='w', format='matroska')
        
        # We pass all strict C++ equivalents directly in the options dictionary.
        # '+global_header' replaces the failing bitwise flag logic.
        codec_options = {
            'g': '30', 
            'max_b_frames': '0',
            'flags': '+global_header'
        }
        
        self.stream = self.container.add_stream(
            VIDEO_CODEC, 
            rate=FRAME_FPS, 
            options=codec_options
        )
        self.stream.width = FRAME_WIDTH
        self.stream.height = FRAME_HEIGHT
        self.stream.pix_fmt = 'yuv420p'

    def __del__(self):
        try:
            self.finalize()
        except Exception:
            pass

    def embed_data_in_frame(self, data: bytearray) -> np.ndarray:
        byte_array = np.frombuffer(data, dtype=np.uint8)
        bit_array = np.unpackbits(byte_array)
        
        total_bits = min(len(bit_array), self.layout.bits_per_frame)
        active_bits = bit_array[:total_bits]
        selected_blocks = PRECOMPUTED_BLOCKS[active_bits]
        
        frame_blocks = np.full((self.layout.total_blocks, 8, 8), 128, dtype=np.uint8)
        frame_blocks[:len(selected_blocks)] = selected_blocks
        
        grid_2d = frame_blocks.reshape((self.layout.blocks_per_col, self.layout.blocks_per_row, 8, 8))
        final_image = grid_2d.swapaxes(1, 2).reshape((self.layout.frame_height, self.layout.frame_width))
        
        return np.ascontiguousarray(final_image)

    def encode_frame(self):
        image = self.embed_data_in_frame(self.frame_data_buffer)
        
        # Create the grayscale frame, then reformat it to yuv420p for YouTube
        raw_frame = av.VideoFrame.from_ndarray(image, format='gray')
        frame = raw_frame.reformat(format='yuv420p')
        
        # Let PyAV automatically handle PTS and time_base based on the stream rate.
        for packet in self.stream.encode(frame):
            self.container.mux(packet)
            
        self.frame_index += 1

    def add_packet(self, packet: Packet):
        if self.finalized:
            raise RuntimeError("Encoder already finalized")
        max_bytes = self.layout.bytes_per_frame
        if len(self.frame_data_buffer) + len(packet.bytes) > max_bytes:
            self.flush_frame_buffer()
        self.frame_data_buffer.extend(packet.bytes)

    def encode_packets(self, packets: List[Packet]):
        for pkt in packets:
            self.add_packet(pkt)

    def flush_frame_buffer(self):
        if not self.frame_data_buffer:
            return
        self.encode_frame()
        self.frame_data_buffer.clear()

    def finalize(self):
        if self.finalized: return
        self.finalized = True
        self.flush_frame_buffer()
        
        # YouTube Fix: Pad the video to be at least 2 seconds (60 frames) long
        MINIMUM_FRAMES = FRAME_FPS * 2
        if self.frame_index < MINIMUM_FRAMES:
            blank_image = np.full((self.layout.frame_height, self.layout.frame_width), 128, dtype=np.uint8)
            blank_image = np.ascontiguousarray(blank_image)
            
            while self.frame_index < MINIMUM_FRAMES:
                raw_frame = av.VideoFrame.from_ndarray(blank_image, format='gray')
                frame = raw_frame.reformat(format='yuv420p')
                for packet in self.stream.encode(frame):
                    self.container.mux(packet)
                self.frame_index += 1
        
        for packet in self.stream.encode():
            self.container.mux(packet)
            
        self.container.close()