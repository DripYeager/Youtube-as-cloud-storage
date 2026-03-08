from enum import IntFlag
from dataclasses import dataclass

# Video Parameters
FRAME_WIDTH = 3840
FRAME_HEIGHT = 2160
FRAME_FPS = 30

VIDEO_CODEC = "ffv1" # Lossless codec is critical
VIDEO_CONTAINER = "mkv"

# Encoding Parameters
CHUNK_SIZE_BYTES = 1024 * 1024 # 1 MiB
CRYPTO_AEAD_TAG_BYTES = 16
CHUNK_SIZE_PLAIN_MAX_ENCRYPTED = CHUNK_SIZE_BYTES - 4 - CRYPTO_AEAD_TAG_BYTES
SYMBOL_SIZE_BYTES = 256
REPAIR_OVERHEAD = 1.00
INCLUDE_SOURCE = True
BITS_PER_BLOCK = 1
COEFFICIENT_STRENGTH = 150.0

# Using IntFlag for bitwise operations (e.g., Flags.IsRepairSymbol | Flags.LastChunk)
class Flags(IntFlag):
    NoneFlag = 0
    IsRepairSymbol = 1 << 0
    LastChunk = 1 << 1
    Encrypted = 1 << 2
    UseXXHash = 1 << 3

# Header Scheme
MAGIC_ID = 0x59544653
VERSION_ID = 1
VERSION_ID_V2 = 2

# Field Sizes (in bytes)
MAGIC_SIZE = 4
VERSION_SIZE = 1
FLAGS_SIZE = 1
FILE_ID_SIZE = 16
CHUNK_INDEX_SIZE = 4
CHUNK_SIZE_SIZE = 4
SYMBOL_SIZE_SIZE = 2
K_SIZE = 4
ESI_SIZE = 4
PAYLOAD_LEN_SIZE = 2
ORIGINAL_SIZE_SIZE = 4
CRC_SIZE = 4

# V1 Header Offsets
MAGIC_OFF = 0
VERSION_OFF = MAGIC_OFF + MAGIC_SIZE
FLAGS_OFF = VERSION_OFF + VERSION_SIZE
FILE_ID_OFF = FLAGS_OFF + FLAGS_SIZE
CHUNK_INDEX_OFF = FILE_ID_OFF + FILE_ID_SIZE
CHUNK_SIZE_OFF = CHUNK_INDEX_OFF + CHUNK_INDEX_SIZE
SYMBOL_SIZE_OFF = CHUNK_SIZE_OFF + CHUNK_SIZE_SIZE
K_OFF = SYMBOL_SIZE_OFF + SYMBOL_SIZE_SIZE
ESI_OFF = K_OFF + K_SIZE
PAYLOAD_LEN_OFF = ESI_OFF + ESI_SIZE
CRC_OFF = PAYLOAD_LEN_OFF + PAYLOAD_LEN_SIZE
HEADER_SIZE = CRC_OFF + CRC_SIZE

# V2 Header Offsets (Includes original_size for small-file padding fixes)
ORIGINAL_SIZE_OFF = PAYLOAD_LEN_OFF + PAYLOAD_LEN_SIZE
CRC_OFF_V2 = ORIGINAL_SIZE_OFF + ORIGINAL_SIZE_SIZE
HEADER_SIZE_V2 = CRC_OFF_V2 + CRC_SIZE

@dataclass
class FrameLayout:
    frame_width: int
    frame_height: int
    blocks_per_row: int
    blocks_per_col: int
    total_blocks: int
    bits_per_frame: int
    bytes_per_frame: int