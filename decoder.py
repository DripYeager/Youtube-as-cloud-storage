import math
from dataclasses import dataclass
from typing import List, Dict, Optional
from reedsolo import RSCodec, ReedSolomonError

from config import (
    MAGIC_ID, VERSION_ID_V2, HEADER_SIZE_V2, HEADER_SIZE,
    MAGIC_OFF, VERSION_OFF, FLAGS_OFF, FILE_ID_OFF, CHUNK_INDEX_OFF,
    CHUNK_SIZE_OFF, ORIGINAL_SIZE_OFF, SYMBOL_SIZE_OFF, K_OFF, ESI_OFF,
    PAYLOAD_LEN_OFF, CRC_OFF_V2, CRC_OFF, Flags, REPAIR_OVERHEAD
)
from integrity import HashAlgorithm, packet_checksum, get_sha256_hex

MAX_DATA_SYMBOLS = 127

@dataclass
class PacketHeader:
    magic: int = 0
    version: int = 0
    flags: int = 0
    file_id: bytes = b''
    chunk_index: int = 0
    chunk_size: int = 0
    original_size: int = 0
    symbol_size: int = 0
    k: int = 0
    esi: int = 0
    payload_len: int = 0
    crc: int = 0

@dataclass
class DecodedPacket:
    header: PacketHeader
    payload: bytes

@dataclass
class ChunkDecodeResult:
    chunk_index: int
    data: bytes
    sha256: str
    success: bool

class StripeDecoder:
    """Handles Erasure Recovery for a single mathematical stripe."""
    def __init__(self, s: int, K_s: int, E_s: int, symbol_size: int):
        self.s = s
        self.K_s = K_s
        self.E_s = E_s
        self.symbol_size = symbol_size
        self.received_source: Dict[int, bytes] = {} 
        self.received_repair: Dict[int, bytes] = {} 
        self.decoded = False
        self.recovered_source: Dict[int, bytes] = {}
        
    def add_source(self, src_idx: int, payload: bytes):
        if not self.decoded and src_idx not in self.received_source:
            self.received_source[src_idx] = payload
            
    def add_repair(self, rep_idx: int, payload: bytes):
        if not self.decoded and rep_idx not in self.received_repair:
            self.received_repair[rep_idx] = payload
            
    def is_ready(self) -> bool:
        return self.decoded or (len(self.received_source) + len(self.received_repair) >= self.K_s)
        
    def decode(self) -> bool:
        if self.decoded: return True
        if len(self.received_source) == self.K_s:
            self.recovered_source = self.received_source.copy()
            self.decoded = True
            return True
            
        if not self.is_ready(): return False
            
        rs = RSCodec(self.E_s)
        erasures = []
        for i in range(self.K_s):
            if i not in self.received_source: erasures.append(i)
        for r in range(self.E_s):
            if r not in self.received_repair: erasures.append(self.K_s + r)
                
        self.recovered_source = self.received_source.copy()
        
        # Recover all missing bytes using explicit Erasure indices
        for byte_idx in range(self.symbol_size):
            encoded_stream = bytearray(self.K_s + self.E_s)
            for i in range(self.K_s):
                if i in self.received_source:
                    encoded_stream[i] = self.received_source[i][byte_idx]
            for r in range(self.E_s):
                if r in self.received_repair:
                    encoded_stream[self.K_s + r] = self.received_repair[r][byte_idx]
                    
            try:
                decoded, _, _ = rs.decode(encoded_stream, erase_pos=erasures)
            except ReedSolomonError:
                return False
                
            for i in range(self.K_s):
                if i not in self.received_source:
                    if i not in self.recovered_source:
                        self.recovered_source[i] = bytearray(self.symbol_size)
                    self.recovered_source[i][byte_idx] = decoded[i]
                    
        self.decoded = True
        for i in self.recovered_source:
            self.recovered_source[i] = bytes(self.recovered_source[i])
        return True

class ChunkDecoder:
    def __init__(self, chunk_index: int, chunk_size: int, k: int, symbol_size: int, original_size: int):
        self.chunk_index = chunk_index
        self.chunk_size = chunk_size
        self.original_size = original_size
        self.k = k
        self.symbol_size = symbol_size
        
        # Recalculate the exact same stripes the Encoder built
        self.S = math.ceil(self.k / MAX_DATA_SYMBOLS)
        self.stripe_E = []
        max_E = 0
        
        for s in range(self.S):
            K_s = len([i for i in range(self.k) if i % self.S == s])
            E_s = math.ceil(K_s * REPAIR_OVERHEAD)
            self.stripe_E.append(E_s)
            if E_s > max_E: max_E = E_s
                
        self.repair_esi_to_stripe = {}
        next_esi = self.k + 1
        for r in range(max_E):
            for s in range(self.S):
                if r < self.stripe_E[s]:
                    self.repair_esi_to_stripe[next_esi] = (s, r)
                    next_esi += 1
                    
        self.stripes = {}
        for s in range(self.S):
            K_s = len([i for i in range(self.k) if i % self.S == s])
            self.stripes[s] = StripeDecoder(s, K_s, self.stripe_E[s], self.symbol_size)
            
        self.decoded = False
        self.decoded_data = b""

    def add_packet(self, esi: int, payload: bytes) -> bool:
        if self.decoded: return True
        
        if esi <= self.k:
            i = esi - 1
            s = i % self.S
            src_idx = i // self.S
            self.stripes[s].add_source(src_idx, payload)
        else:
            if esi in self.repair_esi_to_stripe:
                s, r = self.repair_esi_to_stripe[esi]
                self.stripes[s].add_repair(r, payload)
                
        if all(self.stripes[s].is_ready() for s in range(self.S)):
            return self._try_decode()
        return False

    def _try_decode(self) -> bool:
        for s in range(self.S):
            if not self.stripes[s].decode(): return False
                
        assembled = bytearray(self.k * self.symbol_size)
        for s in range(self.S):
            for src_idx, data in self.stripes[s].recovered_source.items():
                i = src_idx * self.S + s
                start = i * self.symbol_size
                assembled[start:start+self.symbol_size] = data
                
        self.decoded_data = bytes(assembled[:self.original_size])
        self.decoded = True
        return True

    def consume_decoded_data(self) -> bytes:
        if not self.decoded:
            raise RuntimeError("data not yet decoded")
        return self.decoded_data

class Decoder:
    def __init__(self):
        self.id: Optional[bytes] = None
        self.encrypted = False
        self.active_decoders: Dict[int, ChunkDecoder] = {}
        self.completed_chunks: Dict[int, bytes] = {}
        self.total_packets = 0

    @staticmethod
    def parse_packet(packet_data: bytes) -> Optional[DecodedPacket]:
        if len(packet_data) < HEADER_SIZE: return None
        version = packet_data[VERSION_OFF]
        if version not in (1, VERSION_ID_V2): return None

        header_size = HEADER_SIZE_V2 if version == VERSION_ID_V2 else HEADER_SIZE
        if len(packet_data) < header_size: return None

        hdr = PacketHeader()
        hdr.magic = int.from_bytes(packet_data[MAGIC_OFF:MAGIC_OFF+4], 'little')
        if hdr.magic != MAGIC_ID: return None

        hdr.version = version
        hdr.flags = packet_data[FLAGS_OFF]
        hdr.file_id = packet_data[FILE_ID_OFF:FILE_ID_OFF+16]
        hdr.chunk_index = int.from_bytes(packet_data[CHUNK_INDEX_OFF:CHUNK_INDEX_OFF+4], 'little')
        hdr.chunk_size = int.from_bytes(packet_data[CHUNK_SIZE_OFF:CHUNK_SIZE_OFF+4], 'little')
        
        if version == VERSION_ID_V2:
            hdr.original_size = int.from_bytes(packet_data[ORIGINAL_SIZE_OFF:ORIGINAL_SIZE_OFF+4], 'little')
            crc_offset = CRC_OFF_V2
        else:
            hdr.original_size = hdr.chunk_size
            crc_offset = CRC_OFF

        hdr.symbol_size = int.from_bytes(packet_data[SYMBOL_SIZE_OFF:SYMBOL_SIZE_OFF+2], 'little')
        hdr.k = int.from_bytes(packet_data[K_OFF:K_OFF+4], 'little')
        hdr.esi = int.from_bytes(packet_data[ESI_OFF:ESI_OFF+4], 'little')
        hdr.payload_len = int.from_bytes(packet_data[PAYLOAD_LEN_OFF:PAYLOAD_LEN_OFF+2], 'little')
        hdr.crc = int.from_bytes(packet_data[crc_offset:crc_offset+4], 'little')

        if len(packet_data) < header_size + hdr.symbol_size: return None

        payload = packet_data[header_size : header_size + hdr.symbol_size]
        return DecodedPacket(header=hdr, payload=payload)

    @staticmethod
    def validate_raw_packet_crc(packet_data: bytes) -> bool:
        if len(packet_data) < HEADER_SIZE: return False
        version = packet_data[VERSION_OFF]
        header_size = HEADER_SIZE_V2 if version == VERSION_ID_V2 else HEADER_SIZE
        crc_offset = CRC_OFF_V2 if version == VERSION_ID_V2 else CRC_OFF

        symbol_size = int.from_bytes(packet_data[SYMBOL_SIZE_OFF:SYMBOL_SIZE_OFF+2], 'little')
        if len(packet_data) < header_size + symbol_size: return False

        stored_crc = int.from_bytes(packet_data[crc_offset:crc_offset+4], 'little')
        flags = packet_data[FLAGS_OFF]
        algo = HashAlgorithm.XXHash32 if (flags & Flags.UseXXHash) else HashAlgorithm.CRC32

        header_span = packet_data[:header_size]
        payload_span = packet_data[header_size : header_size + symbol_size]
        
        computed_crc = packet_checksum(header_span, payload_span, crc_offset, algo, 4)
        return stored_crc == computed_crc

    def process_packet(self, packet_data: bytes) -> Optional[ChunkDecodeResult]:
        self.total_packets += 1
        if not self.validate_raw_packet_crc(packet_data): return None

        parsed = self.parse_packet(packet_data)
        if not parsed: return None
        hdr = parsed.header
        
        if self.id is None:
            self.id = hdr.file_id
            self.encrypted = bool(hdr.flags & Flags.Encrypted)

        if hdr.chunk_index in self.completed_chunks: return None

        if hdr.chunk_index not in self.active_decoders:
            self.active_decoders[hdr.chunk_index] = ChunkDecoder(
                hdr.chunk_index, hdr.chunk_size, hdr.k, hdr.symbol_size, hdr.original_size
            )

        decoder = self.active_decoders[hdr.chunk_index]
        if decoder.add_packet(hdr.esi, parsed.payload):
            result_data = decoder.consume_decoded_data()
            result = ChunkDecodeResult(
                chunk_index=hdr.chunk_index, data=result_data,
                sha256=get_sha256_hex(result_data), success=True
            )
            self.completed_chunks[hdr.chunk_index] = result_data
            del self.active_decoders[hdr.chunk_index]
            return result
        return None

    def assemble_file(self, expected_chunks: int) -> Optional[bytes]:
        if len(self.completed_chunks) != expected_chunks: return None
        for idx in range(expected_chunks):
            if idx not in self.completed_chunks: return None
                
        assembled = bytearray()
        for idx in range(expected_chunks):
            assembled.extend(self.completed_chunks[idx])
            
        return bytes(assembled)

    def write_assembled_file(self, output_path: str, expected_chunks: int) -> bool:
        data = self.assemble_file(expected_chunks)
        if data is None: return False
            
        try:
            with open(output_path, 'wb') as f:
                f.write(data)
            return True
        except IOError:
            return False