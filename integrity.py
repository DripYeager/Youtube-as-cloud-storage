import hashlib
import zlib
import xxhash
from enum import Enum

class HashAlgorithm(Enum):
    CRC32 = 1
    XXHash32 = 2

def get_sha256_hex(data: bytes) -> str:
    """Returns the hex string of the SHA256 hash of the data."""
    return hashlib.sha256(data).hexdigest()

def calculate_crc32(data: bytes, seed: int = 0) -> int:
    """Calculates standard CRC32. seed is equivalent to the starting value."""
    return zlib.crc32(data, seed) & 0xFFFFFFFF

def calculate_xxhash32(data: bytes, seed: int = 0) -> int:
    """Calculates XXHash32."""
    return xxhash.xxh32_intdigest(data, seed=seed)

def _get_zeroed_header_data(header: bytes, crc_offset: int, crc_size: int = 4) -> bytearray:
    """
    To calculate the checksum of a packet, we must pretend the CRC field 
    in the header is filled with zeros.
    """
    temp_header = bytearray(header)
    # Zero out the bytes where the CRC will be stored
    temp_header[crc_offset : crc_offset + crc_size] = b'\x00' * crc_size
    return temp_header

def packet_crc32(header: bytes, payload: bytes, crc_offset: int, crc_size: int = 4) -> int:
    """Calculates the CRC32 of the header + payload, ignoring the CRC field itself."""
    temp_header = _get_zeroed_header_data(header, crc_offset, crc_size)
    
    # Calculate CRC of the modified header, then continue the calculation with the payload
    header_crc = zlib.crc32(temp_header)
    final_crc = zlib.crc32(payload, header_crc)
    
    return final_crc & 0xFFFFFFFF

def packet_xxhash32(header: bytes, payload: bytes, crc_offset: int, crc_size: int = 4) -> int:
    """Calculates the XXHash32 of the header + payload, ignoring the CRC field itself."""
    temp_header = _get_zeroed_header_data(header, crc_offset, crc_size)
    
    x = xxhash.xxh32()
    x.update(temp_header)
    x.update(payload)
    return x.intdigest()

def packet_checksum(header: bytes, payload: bytes, crc_offset: int, algo: HashAlgorithm, crc_size: int = 4) -> int:
    """Routes to the correct checksum algorithm."""
    if algo == HashAlgorithm.XXHash32:
        return packet_xxhash32(header, payload, crc_offset, crc_size)
    return packet_crc32(header, payload, crc_offset, crc_size)

def verify_packet_crc32(header: bytes, payload: bytes, crc_offset: int, crc_size: int = 4) -> bool:
    """Extracts the stored CRC from the header and compares it to a newly calculated one."""
    if crc_size != 4 or crc_offset + 4 > len(header):
        return False
        
    # Read the stored 32-bit unsigned integer (Little Endian)
    stored_checksum = int.from_bytes(header[crc_offset : crc_offset + 4], byteorder='little', signed=False)
    computed_checksum = packet_crc32(header, payload, crc_offset, crc_size)
    
    return stored_checksum == computed_checksum