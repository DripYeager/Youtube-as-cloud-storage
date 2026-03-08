import math
from typing import List, Tuple
from reedsolo import RSCodec, ReedSolomonError

from config import (
    MAGIC_ID, VERSION_ID_V2, Flags, SYMBOL_SIZE_BYTES, REPAIR_OVERHEAD,
    INCLUDE_SOURCE, CHUNK_SIZE_BYTES, HEADER_SIZE_V2,
    MAGIC_OFF, VERSION_OFF, FLAGS_OFF, FILE_ID_OFF, CHUNK_INDEX_OFF,
    CHUNK_SIZE_OFF, ORIGINAL_SIZE_OFF, SYMBOL_SIZE_OFF, K_OFF, ESI_OFF,
    PAYLOAD_LEN_OFF, CRC_OFF_V2
)
from integrity import HashAlgorithm, packet_checksum, get_sha256_hex
from video_encoder import Packet

class ChunkManifestEntry:
    def __init__(self):
        self.chunk_index: int = 0
        self.chunk_size: int = 0
        self.original_size: int = 0
        self.sha256: str = ""
        self.N: int = 0
        self.T: int = 0

# Reed-Solomon can only handle 255 symbols total. 
# We reserve up to 128 for ECC, leaving 127 max for Data.
MAX_DATA_SYMBOLS = 127 

class Encoder:
    def __init__(self, file_id: bytes, hash_algo: HashAlgorithm = HashAlgorithm.CRC32):
        if len(file_id) != 16:
            raise ValueError("FileId must be exactly 16 bytes")
        self.id = file_id
        self.algo = hash_algo

    def _write_u16_le(self, buffer: bytearray, offset: int, value: int):
        buffer[offset : offset + 2] = value.to_bytes(2, byteorder='little', signed=False)

    def _write_u32_le(self, buffer: bytearray, offset: int, value: int):
        buffer[offset : offset + 4] = value.to_bytes(4, byteorder='little', signed=False)

    def _build_flags(self, block_id: int, num_source: int, is_last_chunk: bool, encrypted: bool) -> int:
        flags = Flags.NoneFlag
        if block_id > num_source:
            flags |= Flags.IsRepairSymbol
        if is_last_chunk:
            flags |= Flags.LastChunk
        if encrypted:
            flags |= Flags.Encrypted
        if self.algo == HashAlgorithm.XXHash32:
            flags |= Flags.UseXXHash
        return int(flags)

    def _write_packet_header(
        self, dest: bytearray, chunk_index: int, chunk_size: int,
        original_size: int, symbol_size: int, num_source: int,
        block_id: int, payload_length: int, flags: int, payload: bytes
    ):
        self._write_u32_le(dest, MAGIC_OFF, MAGIC_ID)
        dest[VERSION_OFF] = VERSION_ID_V2
        dest[FLAGS_OFF] = flags
        dest[FILE_ID_OFF : FILE_ID_OFF + 16] = self.id
        self._write_u32_le(dest, CHUNK_INDEX_OFF, chunk_index)
        self._write_u32_le(dest, CHUNK_SIZE_OFF, chunk_size)
        self._write_u32_le(dest, ORIGINAL_SIZE_OFF, original_size)
        self._write_u16_le(dest, SYMBOL_SIZE_OFF, symbol_size)
        self._write_u32_le(dest, K_OFF, num_source)
        self._write_u32_le(dest, ESI_OFF, block_id)
        self._write_u16_le(dest, PAYLOAD_LEN_OFF, payload_length)
        self._write_u32_le(dest, CRC_OFF_V2, 0)

        header_span = bytes(dest[:HEADER_SIZE_V2])
        crc = packet_checksum(header_span, payload, CRC_OFF_V2, self.algo, 4)
        self._write_u32_le(dest, CRC_OFF_V2, crc)

    def encode_chunk(self, chunk_index: int, chunk_data: bytes, is_last_chunk: bool, encrypted: bool = False) -> Tuple[List[Packet], ChunkManifestEntry]:
        if len(chunk_data) > CHUNK_SIZE_BYTES:
            raise RuntimeError("chunkData larger than CHUNK_SIZE_BYTES")

        min_size = SYMBOL_SIZE_BYTES * 2
        original_size = len(chunk_data)
        
        data_to_encode = bytearray(chunk_data)
        if len(data_to_encode) < min_size:
            data_to_encode.extend(b'\x00' * (min_size - len(data_to_encode)))
            
        # ---- THE FIX ----
        # Pad the data to be a perfect multiple of SYMBOL_SIZE_BYTES (256)
        # to prevent out-of-bounds indexing during the column-wise math.
        remainder = len(data_to_encode) % SYMBOL_SIZE_BYTES
        if remainder != 0:
            data_to_encode.extend(b'\x00' * (SYMBOL_SIZE_BYTES - remainder))
        # -----------------
            
        chunk_size = len(data_to_encode)
        num_source = chunk_size // SYMBOL_SIZE_BYTES
        
        manifest = ChunkManifestEntry()
        manifest.chunk_index = chunk_index
        manifest.chunk_size = chunk_size
        manifest.original_size = original_size
        manifest.T = SYMBOL_SIZE_BYTES
        manifest.N = num_source
        manifest.sha256 = get_sha256_hex(chunk_data)

        # 1. Calculate how many mathematical stripes we need
        S = math.ceil(num_source / MAX_DATA_SYMBOLS)
        stripes_src = [[] for _ in range(S)]
        
        # Interleave symbols into stripes to spread damage
        for i in range(num_source):
            stripes_src[i % S].append(i)
            
        stripe_E = []
        max_E = 0
        
        for s in range(S):
            K_s = len(stripes_src[s])
            E_s = math.ceil(K_s * REPAIR_OVERHEAD)
            stripe_E.append(E_s)
            if E_s > max_E:
                max_E = E_s
                
        # 2. Assign Global Encoding Symbol IDs (ESI) sequentially across all stripes
        repair_esi_to_stripe = {}
        next_esi = num_source + 1
        for r in range(max_E):
            for s in range(S):
                if r < stripe_E[s]:
                    repair_esi_to_stripe[next_esi] = (s, r)
                    next_esi += 1
                    
        # 3. Perform byte-wise Reed-Solomon per stripe
        repair_symbols_data = {} 
        for s in range(S):
            K_s = len(stripes_src[s])
            E_s = stripe_E[s]
            if E_s == 0: continue
                
            rs = RSCodec(E_s)
            src_blocks = []
            for i in stripes_src[s]:
                start = i * SYMBOL_SIZE_BYTES
                src_blocks.append(data_to_encode[start:start+SYMBOL_SIZE_BYTES])
                
            rep_blocks = [bytearray(SYMBOL_SIZE_BYTES) for _ in range(E_s)]
            
            # Since RS operates on bytes, we run it down the column of each symbol
            for byte_idx in range(SYMBOL_SIZE_BYTES):
                msg = bytearray(src_blocks[i][byte_idx] for i in range(K_s))
                try:
                    encoded = rs.encode(msg)
                except ReedSolomonError as e:
                    raise RuntimeError(f"RS Encode failed: {e}")
                    
                ecc = encoded[K_s:]
                for r in range(E_s):
                    rep_blocks[r][byte_idx] = ecc[r]
                    
            for esi, (st, r_idx) in repair_esi_to_stripe.items():
                if st == s:
                    repair_symbols_data[esi] = rep_blocks[r_idx]

        # 4. Bake everything into video packets
        packets = []
        if INCLUDE_SOURCE:
            for i in range(num_source):
                esi = i + 1
                start = i * SYMBOL_SIZE_BYTES
                payload = data_to_encode[start:start+SYMBOL_SIZE_BYTES]
                packet_bytes = bytearray(HEADER_SIZE_V2 + SYMBOL_SIZE_BYTES)
                packet_bytes[HEADER_SIZE_V2:] = payload
                flags = self._build_flags(esi, num_source, is_last_chunk, encrypted)
                
                self._write_packet_header(
                    dest=packet_bytes, chunk_index=chunk_index, chunk_size=chunk_size,
                    original_size=original_size, symbol_size=SYMBOL_SIZE_BYTES,
                    num_source=num_source, block_id=esi, payload_length=SYMBOL_SIZE_BYTES,
                    flags=flags, payload=bytes(payload)
                )
                packets.append(Packet(bytes=bytes(packet_bytes)))
                
        for esi in sorted(repair_symbols_data.keys()):
            payload = repair_symbols_data[esi]
            packet_bytes = bytearray(HEADER_SIZE_V2 + SYMBOL_SIZE_BYTES)
            packet_bytes[HEADER_SIZE_V2:] = payload
            flags = self._build_flags(esi, num_source, is_last_chunk, encrypted)
            
            self._write_packet_header(
                dest=packet_bytes, chunk_index=chunk_index, chunk_size=chunk_size,
                original_size=original_size, symbol_size=SYMBOL_SIZE_BYTES,
                num_source=num_source, block_id=esi, payload_length=SYMBOL_SIZE_BYTES,
                flags=flags, payload=bytes(payload)
            )
            packets.append(Packet(bytes=bytes(packet_bytes)))
            
        return packets, manifest