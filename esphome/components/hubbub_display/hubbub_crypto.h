#pragma once
// SHA-256, HMAC-SHA256 and PBKDF2-HMAC-SHA256 for proving an adult's PIN to Hubbub
// (custom_components/hubbub/domain/pin.py, display_proof). PBKDF2 runs in slices, so
// the screen keeps moving while it works.
//
// Hubbub hashes PINs with 60,000 rounds, 120,000 SHA-256 blocks. In C++ that is about
// 3.8 s of CPU on an ESP32-S3 (measured), so where the chip's SHA unit can continue
// from a saved state, each block goes through it instead. The plain C++ stays for other
// chips and for the simulator on a PC.

#include <cstddef>
#include <cstdint>
#include <cstring>
#include <string>

#ifdef USE_ESP32
#include "soc/soc_caps.h"
#if SOC_SHA_SUPPORTED && SOC_SHA_SUPPORT_RESUME
#include "sha/sha_core.h"
#define HUBBUB_SHA_HARDWARE
#endif
#endif

namespace esphome::hubbub_display::crypto {

/// While one of these lives, the SHA unit belongs to us (if the chip has one).
class Hardware {
 public:
#ifdef HUBBUB_SHA_HARDWARE
  Hardware() {
    esp_sha_acquire_hardware();
    esp_sha_set_mode(SHA2_256);
  }
  ~Hardware() { esp_sha_release_hardware(); }
  /// One block, continuing from ``state`` (the unit's layout: the digest's bytes);
  /// the result goes to ``out`` in the same layout. All three are word aligned.
  static void block(const void *state, const void *data, void *out) {
    esp_sha_write_digest_state(SHA2_256, const_cast<void *>(state));
    esp_sha_block(SHA2_256, data, false);
    esp_sha_read_digest_state(SHA2_256, out);  // waits until the block is done
  }
#endif
};

class Sha256 {
 public:
  Sha256() { this->init(); }
  void init() {
    static const uint32_t START[8] = {0x6a09e667, 0xbb67ae85, 0x3c6ef372, 0xa54ff53a,
                                      0x510e527f, 0x9b05688c, 0x1f83d9ab, 0x5be0cd19};
    memcpy(this->h_, START, sizeof(START));
    this->used_ = 0;
    this->total_ = 0;
  }
  /// Continue from a state that has already taken ``done`` bytes (whole blocks).
  void resume(const uint32_t state[8], uint64_t done) {
    memcpy(this->h_, state, sizeof(this->h_));
    this->used_ = 0;
    this->total_ = done;
  }
  void update(const uint8_t *data, size_t len) {
    this->total_ += len;
    while (len > 0) {
      size_t take = 64 - this->used_;
      if (take > len)
        take = len;
      memcpy(this->block_ + this->used_, data, take);
      this->used_ += take;
      data += take;
      len -= take;
      if (this->used_ == 64) {
        compress(this->h_, this->block_);
        this->used_ = 0;
      }
    }
  }
  void finish(uint8_t out[32]) {
    uint64_t bits = this->total_ * 8;
    uint8_t pad = 0x80;
    this->update_raw_(&pad, 1);
    uint8_t zero = 0;
    while (this->used_ != 56)
      this->update_raw_(&zero, 1);
    uint8_t length[8];
    for (int i = 0; i < 8; i++)
      length[i] = static_cast<uint8_t>(bits >> (56 - 8 * i));
    this->update_raw_(length, 8);
    for (int i = 0; i < 8; i++) {
      out[4 * i] = static_cast<uint8_t>(this->h_[i] >> 24);
      out[4 * i + 1] = static_cast<uint8_t>(this->h_[i] >> 16);
      out[4 * i + 2] = static_cast<uint8_t>(this->h_[i] >> 8);
      out[4 * i + 3] = static_cast<uint8_t>(this->h_[i]);
    }
  }
  const uint32_t *state() const { return this->h_; }

  static void compress(uint32_t h[8], const uint8_t block[64]) {
    static const uint32_t K[64] = {
        0x428a2f98, 0x71374491, 0xb5c0fbcf, 0xe9b5dba5, 0x3956c25b, 0x59f111f1, 0x923f82a4, 0xab1c5ed5,
        0xd807aa98, 0x12835b01, 0x243185be, 0x550c7dc3, 0x72be5d74, 0x80deb1fe, 0x9bdc06a7, 0xc19bf174,
        0xe49b69c1, 0xefbe4786, 0x0fc19dc6, 0x240ca1cc, 0x2de92c6f, 0x4a7484aa, 0x5cb0a9dc, 0x76f988da,
        0x983e5152, 0xa831c66d, 0xb00327c8, 0xbf597fc7, 0xc6e00bf3, 0xd5a79147, 0x06ca6351, 0x14292967,
        0x27b70a85, 0x2e1b2138, 0x4d2c6dfc, 0x53380d13, 0x650a7354, 0x766a0abb, 0x81c2c92e, 0x92722c85,
        0xa2bfe8a1, 0xa81a664b, 0xc24b8b70, 0xc76c51a3, 0xd192e819, 0xd6990624, 0xf40e3585, 0x106aa070,
        0x19a4c116, 0x1e376c08, 0x2748774c, 0x34b0bcb5, 0x391c0cb3, 0x4ed8aa4a, 0x5b9cca4f, 0x682e6ff3,
        0x748f82ee, 0x78a5636f, 0x84c87814, 0x8cc70208, 0x90befffa, 0xa4506ceb, 0xbef9a3f7, 0xc67178f2};
    uint32_t w[64];
    for (int i = 0; i < 16; i++)
      w[i] = (uint32_t(block[4 * i]) << 24) | (uint32_t(block[4 * i + 1]) << 16) | (uint32_t(block[4 * i + 2]) << 8) |
             uint32_t(block[4 * i + 3]);
    for (int i = 16; i < 64; i++) {
      uint32_t s0 = rotr(w[i - 15], 7) ^ rotr(w[i - 15], 18) ^ (w[i - 15] >> 3);
      uint32_t s1 = rotr(w[i - 2], 17) ^ rotr(w[i - 2], 19) ^ (w[i - 2] >> 10);
      w[i] = w[i - 16] + s0 + w[i - 7] + s1;
    }
    uint32_t a = h[0], b = h[1], c = h[2], d = h[3], e = h[4], f = h[5], g = h[6], k = h[7];
    for (int i = 0; i < 64; i++) {
      uint32_t t1 = k + (rotr(e, 6) ^ rotr(e, 11) ^ rotr(e, 25)) + ((e & f) ^ (~e & g)) + K[i] + w[i];
      uint32_t t2 = (rotr(a, 2) ^ rotr(a, 13) ^ rotr(a, 22)) + ((a & b) ^ (a & c) ^ (b & c));
      k = g;
      g = f;
      f = e;
      e = d + t1;
      d = c;
      c = b;
      b = a;
      a = t1 + t2;
    }
    h[0] += a;
    h[1] += b;
    h[2] += c;
    h[3] += d;
    h[4] += e;
    h[5] += f;
    h[6] += g;
    h[7] += k;
  }

 protected:
  static uint32_t rotr(uint32_t x, int n) { return (x >> n) | (x << (32 - n)); }
  void update_raw_(const uint8_t *data, size_t len) {
    // like update(), without counting the padding as message
    uint64_t total = this->total_;
    this->update(data, len);
    this->total_ = total;
  }
  uint32_t h_[8];
  alignas(4) uint8_t block_[64];
  size_t used_{0};
  uint64_t total_{0};
};

/// The states after the key's inner and outer block, which every HMAC with that key shares.
struct HmacKey {
  uint32_t inner[8], outer[8];
  void set(const uint8_t *key, size_t len) {
    uint8_t block[64] = {0};
    if (len > 64) {
      Sha256 hash;
      hash.update(key, len);
      hash.finish(block);
    } else {
      memcpy(block, key, len);
    }
    uint8_t pad[64];
    Sha256 hash;
    for (int i = 0; i < 64; i++)
      pad[i] = block[i] ^ 0x36;
    hash.update(pad, 64);
    memcpy(this->inner, hash.state(), sizeof(this->inner));
    hash.init();
    for (int i = 0; i < 64; i++)
      pad[i] = block[i] ^ 0x5c;
    hash.update(pad, 64);
    memcpy(this->outer, hash.state(), sizeof(this->outer));
  }
  void mac(const uint8_t *data, size_t len, uint8_t out[32]) const {
    Sha256 hash;
    hash.resume(this->inner, 64);
    hash.update(data, len);
    uint8_t inner_digest[32];
    hash.finish(inner_digest);
    hash.resume(this->outer, 64);
    hash.update(inner_digest, 32);
    hash.finish(out);
  }
};

/// PBKDF2-HMAC-SHA256 for one 32-byte block, a slice of rounds at a time.
///
/// Each round is HMAC(key, previous 32 bytes): two SHA-256 blocks, each continuing from
/// a state that depends only on the key. So the blocks are laid out once, padding and
/// all, and a round is just: hash ``in_`` into ``out_``, hash ``out_`` into ``in_``.
class Pbkdf2 {
 public:
  void start(const std::string &password, const uint8_t *salt, size_t salt_len, uint32_t rounds) {
    HmacKey key;
    key.set(reinterpret_cast<const uint8_t *>(password.data()), password.size());
    uint8_t first[80];
    size_t n = salt_len > 76 ? 76 : salt_len;
    memcpy(first, salt, n);
    first[n] = 0;
    first[n + 1] = 0;
    first[n + 2] = 0;
    first[n + 3] = 1;  // block number 1
    key.mac(first, n + 4, this->in_);
    memcpy(this->t_, this->in_, 32);
    // after the 32 bytes: the end marker and the length, 64 + 32 bytes = 768 bits
    for (uint8_t *block : {this->in_, this->out_}) {
      memset(block + 32, 0, 32);
      block[32] = 0x80;
      block[62] = 0x03;
      block[63] = 0x00;
    }
    for (int i = 0; i < 8; i++) {
      this->inner_[i] = key.inner[i];
      this->outer_[i] = key.outer[i];
      // the SHA unit's layout of the same states
      this->inner_bytes_[i] = swap(key.inner[i]);
      this->outer_bytes_[i] = swap(key.outer[i]);
    }
    key = HmacKey();
    this->done_ = rounds > 0 ? 1 : 0;
    this->rounds_ = rounds;
  }
  /// Runs up to ``count`` more rounds; true once all are done.
  bool step(uint32_t count) {
    if (this->done_ >= this->rounds_)
      return true;
#ifdef HUBBUB_SHA_HARDWARE
    Hardware hardware;
    while (count-- > 0 && this->done_ < this->rounds_) {
      Hardware::block(this->inner_bytes_, this->in_, this->out_);
      Hardware::block(this->outer_bytes_, this->out_, this->in_);
      this->mix_();
    }
#else
    uint32_t h[8];
    while (count-- > 0 && this->done_ < this->rounds_) {
      memcpy(h, this->inner_, sizeof(h));
      Sha256::compress(h, this->in_);
      put(h, this->out_);
      memcpy(h, this->outer_, sizeof(h));
      Sha256::compress(h, this->out_);
      put(h, this->in_);
      this->mix_();
    }
#endif
    return this->done_ >= this->rounds_;
  }
  const uint8_t *result() const { return this->t_; }
  /// Forget everything about the password.
  void clear() {
    memset(this->in_, 0, sizeof(this->in_));
    memset(this->out_, 0, sizeof(this->out_));
    memset(this->t_, 0, sizeof(this->t_));
    memset(this->inner_, 0, sizeof(this->inner_));
    memset(this->outer_, 0, sizeof(this->outer_));
    memset(this->inner_bytes_, 0, sizeof(this->inner_bytes_));
    memset(this->outer_bytes_, 0, sizeof(this->outer_bytes_));
    this->done_ = this->rounds_ = 0;
  }

 protected:
  static uint32_t swap(uint32_t x) {
    return (x >> 24) | ((x >> 8) & 0xff00) | ((x << 8) & 0xff0000) | (x << 24);
  }
  static void put(const uint32_t h[8], uint8_t *out) {
    for (int i = 0; i < 8; i++) {
      out[4 * i] = static_cast<uint8_t>(h[i] >> 24);
      out[4 * i + 1] = static_cast<uint8_t>(h[i] >> 16);
      out[4 * i + 2] = static_cast<uint8_t>(h[i] >> 8);
      out[4 * i + 3] = static_cast<uint8_t>(h[i]);
    }
  }
  void mix_() {
    for (int i = 0; i < 32; i++)
      this->t_[i] ^= this->in_[i];
    this->done_++;
  }
  alignas(4) uint8_t in_[64]{}, out_[64]{};
  uint8_t t_[32]{};
  uint32_t inner_[8]{}, outer_[8]{}, inner_bytes_[8]{}, outer_bytes_[8]{};
  uint32_t done_{0}, rounds_{0};
};

inline std::string to_hex(const uint8_t *data, size_t len) {
  static const char DIGITS[] = "0123456789abcdef";
  std::string out;
  out.reserve(len * 2);
  for (size_t i = 0; i < len; i++) {
    out += DIGITS[data[i] >> 4];
    out += DIGITS[data[i] & 15];
  }
  return out;
}

/// Bytes from hex; empty if ``text`` is not hex.
inline std::string from_hex(const std::string &text) {
  auto value = [](char c) -> int {
    if (c >= '0' && c <= '9')
      return c - '0';
    if (c >= 'a' && c <= 'f')
      return c - 'a' + 10;
    if (c >= 'A' && c <= 'F')
      return c - 'A' + 10;
    return -1;
  };
  std::string out;
  if (text.size() % 2)
    return out;
  for (size_t i = 0; i < text.size(); i += 2) {
    int hi = value(text[i]), lo = value(text[i + 1]);
    if (hi < 0 || lo < 0)
      return std::string();
    out += static_cast<char>(hi * 16 + lo);
  }
  return out;
}

}  // namespace esphome::hubbub_display::crypto
