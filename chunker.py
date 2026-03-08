import os
from dataclasses import dataclass
from typing import List
from config import CHUNK_SIZE_BYTES

@dataclass
class ChunkSlice:
    offset: int
    length: int

@dataclass
class ChunkedStorageData:
    storage: bytes
    chunks: List[ChunkSlice]

    def get_chunk(self, index: int) -> memoryview:
        """
        Equivalent to the C++ chunkSpan inline function.
        We use memoryview here to create a window into the original bytes 
        without actually copying the data, keeping it fast and memory efficient.
        """
        slice_info = self.chunks[index]
        return memoryview(self.storage)[slice_info.offset : slice_info.offset + slice_info.length]

def chunk_byte_data(data: bytes, chunk_size: int = CHUNK_SIZE_BYTES) -> ChunkedStorageData:
    """Splits raw bytes into manageable chunk slices."""
    size = len(data)
    chunks = []
    
    if size == 0:
        chunks.append(ChunkSlice(0, 0))
    else:
        for offset in range(0, size, chunk_size):
            length = min(chunk_size, size - offset)
            chunks.append(ChunkSlice(offset, length))
            
    return ChunkedStorageData(storage=data, chunks=chunks)

def chunk_file(path: str, chunk_size: int = 0) -> ChunkedStorageData:
    """
    Loads an entire file into memory and calculates chunk slices.
    Warning: Do not use this for massive files to avoid RAM exhaustion.
    Use FileChunkReader instead.
    """
    cs = chunk_size if chunk_size > 0 else CHUNK_SIZE_BYTES
    
    try:
        with open(path, 'rb') as f:
            data = f.read()
    except FileNotFoundError:
        raise RuntimeError("open failed")
        
    return chunk_byte_data(data, cs)

class FileChunkReader:
    """
    Lazily reads chunks from a file on disk. 
    This is highly recommended for large file encoding.
    """
    def __init__(self, path: str, chunk_size: int = 0):
        self.path = path
        self._chunk_size = chunk_size if chunk_size > 0 else CHUNK_SIZE_BYTES
        
        if not os.path.exists(path):
            raise RuntimeError("open failed")
            
        self._file_size = os.path.getsize(path)
        
        # Calculate total chunks
        if self._file_size == 0:
            self._num_chunks = 1
        else:
            self._num_chunks = (self._file_size + self._chunk_size - 1) // self._chunk_size

    def num_chunks(self) -> int:
        return self._num_chunks

    def file_size(self) -> int:
        return self._file_size

    def chunk_size(self) -> int:
        return self._chunk_size

    def read_chunk(self, index: int) -> bytes:
        if index >= self._num_chunks:
            raise RuntimeError("chunk index out of range")
            
        offset = index * self._chunk_size
        if offset >= self._file_size:
            return b""
            
        length = min(self._chunk_size, self._file_size - offset)
        
        try:
            with open(self.path, 'rb') as f:
                f.seek(offset)
                data = f.read(length)
                if not data:
                    raise RuntimeError("read failed")
                return data
        except IOError:
            raise RuntimeError("open failed")