import av
import numpy as np
from typing import List

# Import from our previously created modules
from config import (
    MAGIC_ID, VERSION_ID_V2, HEADER_SIZE, HEADER_SIZE_V2, SYMBOL_SIZE_BYTES, BITS_PER_BLOCK
)
from dct_common import DECODER_PROJECTIONS
from video_encoder import compute_frame_layout

MAGIC_BYTES = MAGIC_ID.to_bytes(4, byteorder='little')

class VideoDecoder:
    def __init__(self, input_path: str):
        self.input_path = input_path
        self.layout = compute_frame_layout()
        
        # Initialize PyAV container and isolate the video stream
        self.container = av.open(input_path)
        self.stream = self.container.streams.video[0]
        
        # PyAV provides a pythonic generator that handles all the low-level
        # av_read_frame and avcodec_receive_frame boilerplate for us.
        self.frame_iterator = self.container.decode(self.stream)
        
        self.buffer = bytearray()
        self.frame_index = 0
        self.eof = False

    def total_frames(self) -> int:
        """Attempts to calculate the total frames in the video."""
        if self.stream.frames > 0:
            return self.stream.frames
        # Fallback to calculating from duration and framerate
        if self.stream.duration and self.stream.time_base:
            duration_sec = float(self.stream.duration * self.stream.time_base)
            return int(duration_sec * self.stream.average_rate)
        return -1

    def _extract_data_from_frame(self, frame: av.VideoFrame) -> bytes:
        """
        Extracts the 4K frame, splits it into 8x8 blocks, and uses vector 
        dot products against the projection matrix to recover the bits.
        """
        # --- THE FIX ---
        # If YouTube downscaled the video to 1080p or 720p, this forces PyAV to 
        # upscale it back to exactly 4K (3840x2160) so our 8x8 math doesn't crash.
        frame = frame.reformat(
            width=self.layout.frame_width, 
            height=self.layout.frame_height, 
            format='gray'
        )
        
        # 1. Convert PyAV frame to grayscale numpy array (shape: 2160, 3840)
        image = frame.to_ndarray().astype(np.float32)
        
        # 2. Reshape and swap axes to extract the 8x8 blocks.
        h, w = self.layout.frame_height, self.layout.frame_width
        grid_2d = image.reshape((h // 8, 8, w // 8, 8))
        blocks = grid_2d.swapaxes(1, 2).reshape((-1, 64))
        
        # 3. Get the relevant projection vectors
        proj = DECODER_PROJECTIONS[:BITS_PER_BLOCK].T  # Shape: (64, BITS_PER_BLOCK)
        
        # 4. Perform massive matrix multiplication for all blocks at once
        dot_products = np.dot(blocks, proj)  # Shape: (Total Blocks, BITS_PER_BLOCK)
        
        # 5. If the dot product is > 0, the bit is 1. Otherwise, 0.
        bits = (dot_products > 0.0).astype(np.uint8).flatten()
        
        # 6. Pack the 1s and 0s back into actual bytes (8 bits = 1 byte)
        byte_data = np.packbits(bits)
        return byte_data.tobytes()

    def _extract_packets_from_buffer(self) -> List[bytes]:
        """
        Scans the accumulated byte buffer for the MAGIC_BYTES sequence,
        reads the header to find the packet size, and extracts valid packets.
        """
        packets = []
        offset = 0
        buffer_len = len(self.buffer)
        
        while offset + 4 <= buffer_len:
            # Look for the MAGIC_ID start sequence
            idx = self.buffer.find(MAGIC_BYTES, offset)
            if idx == -1:
                break # Not found, wait for more data from the next frame
                
            offset = idx
            
            # Ensure we have enough data to read the Version ID
            if offset + 5 > buffer_len:
                break
                
            version = self.buffer[offset + 4]
            header_size = HEADER_SIZE_V2 if version == VERSION_ID_V2 else HEADER_SIZE
            packet_size = header_size + SYMBOL_SIZE_BYTES
            
            # Ensure the entire packet is in the buffer before slicing
            if offset + packet_size > buffer_len:
                break
                
            # Extract the fully assembled packet
            packet = self.buffer[offset : offset + packet_size]
            packets.append(bytes(packet))
            
            offset += packet_size
            
        # Erase processed data from the buffer to save memory
        self.buffer = self.buffer[offset:]
        return packets

    def decode_next_frame(self) -> List[bytes]:
        """Reads the next frame from the video and returns any complete packets found."""
        if self.eof:
            return []
            
        try:
            frame = next(self.frame_iterator)
            
            # Extract raw bytes from the frame pixels
            raw_data = self._extract_data_from_frame(frame)
            self.buffer.extend(raw_data)
            self.frame_index += 1
            
            # Parse out the complete, structured packets
            return self._extract_packets_from_buffer()
            
        except StopIteration:
            self.eof = True
            # Final attempt to extract anything left in the buffer
            return self._extract_packets_from_buffer()

    def decode_all_frames(self) -> List[bytes]:
        """Utility to decode the entire video in one go."""
        results = []
        while not self.eof:
            results.extend(self.decode_next_frame())
        return results