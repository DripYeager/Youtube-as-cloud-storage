import numpy as np
from config import BITS_PER_BLOCK, COEFFICIENT_STRENGTH

PI_F = np.pi

# The safe, low-frequency coordinates where our data bits will hide
EMBED_POSITIONS = [
    (0, 1),
    (1, 0),
    (1, 1),
    (0, 2),
]

def _generate_cosine_table() -> np.ndarray:
    """Precomputes the cosine values for the DCT to save processing time."""
    table = np.zeros((8, 8), dtype=np.float32)
    for i in range(8):
        for j in range(8):
            table[i, j] = np.cos((2.0 * i + 1.0) * j * PI_F / 16.0)
    return table

COSINE_TABLE = _generate_cosine_table()

def _alpha_f(u: int) -> float:
    """Normalization factor for DCT."""
    return 0.70710678118654752 if u == 0 else 1.0

def _generate_precomputed_blocks() -> np.ndarray:
    """
    Generates the actual 8x8 pixel blocks for every possible bit combination.
    Since BITS_PER_BLOCK is 1, this will generate 2 patterns (one for 0, one for 1).
    """
    num_patterns = 1 << BITS_PER_BLOCK
    patterns = np.zeros((num_patterns, 8, 8), dtype=np.uint8)
    
    # Calculate the base brightness (DC value)
    dc_value = 0.25 * _alpha_f(0) * _alpha_f(0) * 64.0 * 128.0
    
    dc_image = np.zeros((8, 8), dtype=np.float32)
    for x in range(8):
        for y in range(8):
            dc_image[x, y] = (0.25 * _alpha_f(0) * _alpha_f(0) * dc_value * COSINE_TABLE[x, 0] * COSINE_TABLE[y, 0])
            
    # Calculate the basis functions scaled by our desired strength
    embed_basis = np.zeros((4, 8, 8), dtype=np.float32)
    for b in range(BITS_PER_BLOCK):
        u, v = EMBED_POSITIONS[b]
        scale = 0.25 * _alpha_f(u) * _alpha_f(v) * COEFFICIENT_STRENGTH
        for x in range(8):
            for y in range(8):
                embed_basis[b, x, y] = scale * COSINE_TABLE[x, u] * COSINE_TABLE[y, v]
                
    # Combine the DC image with the basis functions to create the final pixel patterns
    for pattern in range(num_patterns):
        for y in range(8):
            for x in range(8):
                val = dc_image[y, x]
                for b in range(BITS_PER_BLOCK):
                    # Extract the bit we are trying to embed
                    bit = (pattern >> (BITS_PER_BLOCK - 1 - b)) & 1
                    # Push positive for 1, negative for 0
                    val += (1.0 if bit else -1.0) * embed_basis[b, y, x]
                
                # Clamp the float value to a valid pixel range (0-255)
                val = np.clip(val, 0.0, 255.0)
                patterns[pattern, y, x] = int(val)
                
    return patterns

PRECOMPUTED_BLOCKS = _generate_precomputed_blocks()

def _generate_decoder_projections() -> np.ndarray:
    """
    Precomputes the flattened basis vectors. The decoder will use a fast 
    dot product against these vectors to extract the hidden bits.
    """
    vectors = np.zeros((4, 64), dtype=np.float32)
    for b in range(BITS_PER_BLOCK):
        u, v = EMBED_POSITIONS[b]
        for x in range(8):
            for y in range(8):
                vectors[b, x * 8 + y] = COSINE_TABLE[x, u] * COSINE_TABLE[y, v]
    return vectors

DECODER_PROJECTIONS = _generate_decoder_projections()

# Note on dot_product_64: 
# The C++ code uses manual SIMD intrinsics here. In our Python implementation, 
# we will simply use `np.dot(block.flatten(), DECODER_PROJECTIONS[b])` in the 
# decoder logic, which achieves the exact same hardware-level acceleration.