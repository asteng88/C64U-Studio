"""
Commodore 1581 (`.d81`) Disk Image Reader & Writer.

Implements the standard Commodore 1581 3.5-inch disk format:
- **80 tracks** (1..80) × **40 sectors per track** (0..39) = **3,200 sectors**
- Exact image size: **819,200 bytes** (3,200 × 256)
- **Track 40** holds header, dual-sector BAM, and multi-sector directory chain:
  - `T40, S0`: Disk header (`[0]=40, [1]=3`, DOS `'D'`, 16-byte disk name, ID, `'3D'`)
  - `T40, S1`: BAM side 0 (tracks 1–40, 6 bytes per track at offset `0x10`)
  - `T40, S2`: BAM side 1 (tracks 41–80, 6 bytes per track at offset `0x10`)
  - `T40, S3..S39`: Directory chain (up to 37 sectors × 8 entries = 296 files)
- Reuses PETSCII and file-type constants from `d64.py`.
- Automatically writes a sibling Firmware 1.2.1 `.cfg` configured with a **1581**
  drive profile when exporting via `save_prg_to_d81(..., write_cfg=True)`.
"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Iterable, List, Optional, Sequence, Tuple, Union

from .d64 import (
    FILE_TYPE_DEL,
    FILE_TYPE_NAMES,
    FILE_TYPE_PRG,
    FILE_TYPE_REL,
    FILE_TYPE_SEQ,
    FILE_TYPE_USR,
    ascii_to_petscii,
    petscii_to_ascii,
)

D81_TRACKS = 80
D81_SECTORS_PER_TRACK = 40
D81_SECTOR_SIZE = 256
D81_TOTAL_SECTORS = D81_TRACKS * D81_SECTORS_PER_TRACK  # 3200
D81_SIZE = D81_TOTAL_SECTORS * D81_SECTOR_SIZE  # 819,200 bytes

D81_HEADER_TRACK = 40
D81_HEADER_SECTOR = 0
D81_BAM1_SECTOR = 1
D81_BAM2_SECTOR = 2
D81_FIRST_DIR_SECTOR = 3
D81_MAX_DIR_SECTORS = D81_SECTORS_PER_TRACK - D81_FIRST_DIR_SECTOR  # 37
D81_MAX_FILES = D81_MAX_DIR_SECTORS * 8  # 296
D81_BAM_ENTRIES_OFFSET = 0x10
D81_BAM_ENTRY_SIZE = 6  # 1 byte free count + 5 bytes (40 bits) sector bitmap

_FILE_TYPE_BY_NAME = {name: code for code, name in FILE_TYPE_NAMES.items()}


def track_sector_to_offset(track: int, sector: int) -> int:
    """Return byte offset of `(track, sector)` in a 1581 D81 image (track 1..80, sector 0..39)."""
    if track < 1 or track > D81_TRACKS:
        raise ValueError(f"Invalid D81 track number: {track} (valid range 1..{D81_TRACKS})")
    if sector < 0 or sector >= D81_SECTORS_PER_TRACK:
        raise ValueError(
            f"Invalid sector {sector} for D81 track {track} (valid range 0..{D81_SECTORS_PER_TRACK - 1})"
        )
    return ((track - 1) * D81_SECTORS_PER_TRACK + sector) * D81_SECTOR_SIZE


def _bam_sector_and_offset(track: int) -> Tuple[int, int]:
    """Return `(bam_sector, byte_offset_within_bam_sector)` for track `1..80`."""
    if 1 <= track <= 40:
        return D81_BAM1_SECTOR, D81_BAM_ENTRIES_OFFSET + (track - 1) * D81_BAM_ENTRY_SIZE
    if 41 <= track <= 80:
        return D81_BAM2_SECTOR, D81_BAM_ENTRIES_OFFSET + (track - 41) * D81_BAM_ENTRY_SIZE
    raise ValueError(f"Track {track} out of range 1..80")


def _mark_sector_allocated(disk: bytearray, track: int, sector: int) -> None:
    """Clear the allocation bit for `(track, sector)` and decrement the track's free sector count."""
    bam_sec, entry_off = _bam_sector_and_offset(track)
    bam_base = track_sector_to_offset(D81_HEADER_TRACK, bam_sec) + entry_off
    byte_idx = 1 + (sector // 8)
    bit_mask = 1 << (sector % 8)
    if disk[bam_base + byte_idx] & bit_mask:
        disk[bam_base + byte_idx] &= ~bit_mask & 0xFF
        if disk[bam_base] > 0:
            disk[bam_base] -= 1


def _is_sector_free(disk: Union[bytes, bytearray], track: int, sector: int) -> bool:
    bam_sec, entry_off = _bam_sector_and_offset(track)
    bam_base = track_sector_to_offset(D81_HEADER_TRACK, bam_sec) + entry_off
    byte_idx = 1 + (sector // 8)
    bit_mask = 1 << (sector % 8)
    return bool(disk[bam_base + byte_idx] & bit_mask)


def _allocation_track_order() -> List[int]:
    """Order tracks radiating outward from Track 40 (excluding Track 40 itself)."""
    order: List[int] = []
    for delta in range(1, 41):
        low = D81_HEADER_TRACK - delta
        high = D81_HEADER_TRACK + delta
        if low >= 1:
            order.append(low)
        if high <= D81_TRACKS:
            order.append(high)
    return order


@dataclass(frozen=True)
class D81Entry:
    filename: str
    file_type: str
    file_type_id: int
    track: int
    sector: int
    blocks: int
    is_closed: bool
    is_locked: bool
    raw_bytes: bytes = b""

    @property
    def is_prg(self) -> bool:
        return self.file_type_id == FILE_TYPE_PRG


@dataclass
class D81Disk:
    disk_name: str
    disk_id: str
    dos_type: str
    entries: List[D81Entry]
    raw_data: bytes

    def read_sector(self, track: int, sector: int) -> bytes:
        offset = track_sector_to_offset(track, sector)
        if offset + D81_SECTOR_SIZE > len(self.raw_data):
            raise ValueError(
                f"Sector T:{track} S:{sector} at offset {offset} exceeds D81 size ({len(self.raw_data)} bytes)"
            )
        return self.raw_data[offset : offset + D81_SECTOR_SIZE]

    def blocks_free(self, *, include_directory_track: bool = False) -> int:
        """Return total free data blocks reported by BAM1 (tracks 1–40) and BAM2 (tracks 41–80)."""
        total = 0
        for track in range(1, D81_TRACKS + 1):
            if track == D81_HEADER_TRACK and not include_directory_track:
                continue
            bam_sec, entry_off = _bam_sector_and_offset(track)
            bam_base = track_sector_to_offset(D81_HEADER_TRACK, bam_sec) + entry_off
            total += self.raw_data[bam_base]
        return total

    def read_file(self, entry: D81Entry) -> bytes:
        """Traverse the sector chain for `entry` and return its raw file bytes."""
        if entry.track == 0:
            return b""
        payload = bytearray()
        track = entry.track
        sector = entry.sector
        visited: set[Tuple[int, int]] = set()
        while track != 0:
            pos = (track, sector)
            if pos in visited:
                break
            visited.add(pos)
            sec = self.read_sector(track, sector)
            next_t = sec[0]
            next_s = sec[1]
            if next_t == 0:
                if next_s > 1:
                    payload.extend(sec[2 : next_s + 1])
                elif next_s == 0:
                    payload.extend(sec[2:256])
                break
            payload.extend(sec[2:256])
            track = next_t
            sector = next_s
        return bytes(payload)

    def extract_file(self, entry: D81Entry) -> bytes:
        return self.read_file(entry)

    def find_file(self, filename: str) -> Optional[D81Entry]:
        target = filename.strip().upper()
        for entry in self.entries:
            if entry.filename.upper() == target:
                return entry
        return None

    def find_entry(self, filename: str) -> Optional[D81Entry]:
        return self.find_file(filename)

    def list_prg_files(self) -> List[D81Entry]:
        return [e for e in self.entries if e.is_prg]

    def extract_all_prgs(self) -> List[Tuple[str, bytes]]:
        out: List[Tuple[str, bytes]] = []
        for entry in self.entries:
            if entry.is_prg:
                data = self.read_file(entry)
                if data:
                    out.append((entry.filename, data))
        return out

    def format_directory(self) -> str:
        lines = [f'0 "{self.disk_name:<16}" {self.disk_id} {self.dos_type}']
        for entry in self.entries:
            lock = "<" if entry.is_locked else " "
            unclosed = "*" if not entry.is_closed else " "
            quoted = f'"{entry.filename}"'
            lines.append(f"{entry.blocks:<4} {quoted:<18} {unclosed}{entry.file_type}{lock}")
        lines.append(f"{self.blocks_free()} BLOCKS FREE.")
        return "\n".join(lines)


def read_d81(source: Union[bytes, bytearray, str, Path]) -> D81Disk:
    """Parse a Commodore 1581 `.d81` image from bytes or a file path."""
    if isinstance(source, (str, Path)):
        p = Path(source).resolve()
        if not p.is_file():
            raise FileNotFoundError(f"D81 disk image not found: {p}")
        data = p.read_bytes()
    else:
        data = bytes(source)

    if len(data) < D81_SIZE:
        raise ValueError(
            f"File is too small to be a valid 1581 D81 image ({len(data):,} bytes, expected {D81_SIZE:,})"
        )

    hdr_off = track_sector_to_offset(D81_HEADER_TRACK, D81_HEADER_SECTOR)
    hdr = data[hdr_off : hdr_off + D81_SECTOR_SIZE]

    first_dir_track = hdr[0] if hdr[0] > 0 else D81_HEADER_TRACK
    first_dir_sector = hdr[1] if hdr[0] > 0 else D81_FIRST_DIR_SECTOR
    disk_name = petscii_to_ascii(hdr[4:20]) or "UNTITLED"
    disk_id = petscii_to_ascii(hdr[22:24]) or "3D"
    dos_type = petscii_to_ascii(hdr[25:27]) or "3D"

    disk = D81Disk(
        disk_name=disk_name,
        disk_id=disk_id,
        dos_type=dos_type,
        entries=[],
        raw_data=data,
    )

    entries: List[D81Entry] = []
    dir_t = first_dir_track
    dir_s = first_dir_sector
    visited: set[Tuple[int, int]] = set()
    while dir_t != 0:
        if (dir_t, dir_s) in visited:
            break
        visited.add((dir_t, dir_s))
        sec = disk.read_sector(dir_t, dir_s)
        next_t = sec[0]
        next_s = sec[1]
        for idx in range(8):
            off = idx * 32
            raw_entry = sec[off : off + 32]
            ftype_raw = raw_entry[2]
            if ftype_raw == 0:
                continue
            ftype_id = ftype_raw & 0x07
            is_closed = bool(ftype_raw & 0x80)
            is_locked = bool(ftype_raw & 0x40)
            type_name = FILE_TYPE_NAMES.get(ftype_id, f"?{ftype_id}")
            first_t = raw_entry[3]
            first_s = raw_entry[4]
            fname = petscii_to_ascii(raw_entry[5:21]) or f"FILE_{len(entries) + 1}"
            blocks = raw_entry[30] | (raw_entry[31] << 8)
            entries.append(
                D81Entry(
                    filename=fname,
                    file_type=type_name,
                    file_type_id=ftype_id,
                    track=first_t,
                    sector=first_s,
                    blocks=blocks,
                    is_closed=is_closed,
                    is_locked=is_locked,
                    raw_bytes=raw_entry,
                )
            )
        if next_t == 0 or (next_t == D81_HEADER_TRACK and next_s == 0xFF):
            break
        dir_t = next_t
        dir_s = next_s

    disk.entries = entries
    return disk


def read_d81_file(
    source: Union[bytes, bytearray, str, Path],
    filename: Optional[str] = None,
) -> Tuple[str, bytes]:
    """Read a named file (or the first PRG) from a `.d81` disk image."""
    disk = read_d81(source)
    if filename:
        entry = disk.find_file(filename)
        if entry is None:
            raise FileNotFoundError(f"File {filename!r} not found in D81 image {disk.disk_name!r}")
        return entry.filename, disk.read_file(entry)
    prgs = disk.list_prg_files()
    if not prgs:
        raise FileNotFoundError(f"No PRG files found in D81 image {disk.disk_name!r}")
    return prgs[0].filename, disk.read_file(prgs[0])


def create_d81(
    disk_name: str = "C64U STUDIO",
    disk_id: str = "3D",
    files: Optional[Sequence[Union[Tuple[str, bytes], Tuple[str, bytes, str]]]] = None,
) -> bytes:
    """Create a formatted 80-track × 40-sector (819,200-byte) Commodore 1581 `.d81` image.

    Supports multi-sector directory chains across `T40 S3..S39` (up to 296 files).
    """
    disk = bytearray(D81_SIZE)
    id_bytes = ascii_to_petscii(disk_id, 2, 0xA0)
    name_bytes = ascii_to_petscii(disk_name, 16, 0xA0)

    # 1. Header Sector (T40, S0)
    hdr_off = track_sector_to_offset(D81_HEADER_TRACK, D81_HEADER_SECTOR)
    disk[hdr_off + 0] = D81_HEADER_TRACK
    disk[hdr_off + 1] = D81_FIRST_DIR_SECTOR
    disk[hdr_off + 2] = 0x44  # DOS version 'D'
    disk[hdr_off + 3] = 0x00
    disk[hdr_off + 4 : hdr_off + 20] = name_bytes
    disk[hdr_off + 20 : hdr_off + 22] = b"\xa0\xa0"
    disk[hdr_off + 22 : hdr_off + 24] = id_bytes
    disk[hdr_off + 24] = 0xA0
    disk[hdr_off + 25 : hdr_off + 27] = b"3D"
    disk[hdr_off + 27 : hdr_off + 29] = b"\xa0\xa0"

    # 2. BAM Side 0 (T40, S1: tracks 1..40) and BAM Side 1 (T40, S2: tracks 41..80)
    bam1_off = track_sector_to_offset(D81_HEADER_TRACK, D81_BAM1_SECTOR)
    disk[bam1_off + 0] = D81_HEADER_TRACK
    disk[bam1_off + 1] = D81_BAM2_SECTOR
    disk[bam1_off + 2] = 0x44
    disk[bam1_off + 3] = 0xBB  # Complement of 'D' (0x44)
    disk[bam1_off + 4 : bam1_off + 6] = id_bytes
    disk[bam1_off + 6] = 0xC0  # I/O byte (verify on, checksum on)
    disk[bam1_off + 7] = 0x00  # Auto-boot loader flag

    bam2_off = track_sector_to_offset(D81_HEADER_TRACK, D81_BAM2_SECTOR)
    disk[bam2_off + 0] = 0x00
    disk[bam2_off + 1] = 0xFF
    disk[bam2_off + 2] = 0x44
    disk[bam2_off + 3] = 0xBB
    disk[bam2_off + 4 : bam2_off + 6] = id_bytes
    disk[bam2_off + 6] = 0xC0
    disk[bam2_off + 7] = 0x00

    for idx in range(40):
        e1 = bam1_off + D81_BAM_ENTRIES_OFFSET + idx * D81_BAM_ENTRY_SIZE
        disk[e1] = D81_SECTORS_PER_TRACK
        disk[e1 + 1 : e1 + 6] = b"\xff\xff\xff\xff\xff"

        e2 = bam2_off + D81_BAM_ENTRIES_OFFSET + idx * D81_BAM_ENTRY_SIZE
        disk[e2] = D81_SECTORS_PER_TRACK
        disk[e2 + 1 : e2 + 6] = b"\xff\xff\xff\xff\xff"

    # Mark header, BAM1, BAM2, and first directory sector allocated on Track 40
    for reserved_s in (D81_HEADER_SECTOR, D81_BAM1_SECTOR, D81_BAM2_SECTOR, D81_FIRST_DIR_SECTOR):
        _mark_sector_allocated(disk, D81_HEADER_TRACK, reserved_s)

    # Terminate initial directory sector (T40, S3)
    cur_dir_sec = D81_FIRST_DIR_SECTOR
    dir_off = track_sector_to_offset(D81_HEADER_TRACK, cur_dir_sec)
    disk[dir_off + 0] = 0x00
    disk[dir_off + 1] = 0xFF

    if not files:
        return bytes(disk)

    if len(files) > D81_MAX_FILES:
        raise ValueError(f"D81 directory supports at most {D81_MAX_FILES} files (got {len(files)})")

    # Build flat list of free data sectors radiating outward from Track 40
    free_sectors: List[Tuple[int, int]] = []
    for t in _allocation_track_order():
        for s in range(D81_SECTORS_PER_TRACK):
            free_sectors.append((t, s))
    alloc_cursor = 0

    for file_idx, item in enumerate(files):
        if len(item) == 2:
            fname, fbytes = item
            ftype_str = "PRG"
        else:
            fname, fbytes, ftype_str = item
        ftype_id = _FILE_TYPE_BY_NAME.get(ftype_str.strip().upper(), FILE_TYPE_PRG)

        # Move to next directory sector if current 8-entry sector is full
        dir_sector_index = file_idx // 8
        entry_slot = file_idx % 8
        target_dir_sec = D81_FIRST_DIR_SECTOR + dir_sector_index
        if target_dir_sec != cur_dir_sec:
            if target_dir_sec >= D81_SECTORS_PER_TRACK:
                raise ValueError("D81 directory track is full")
            prev_off = track_sector_to_offset(D81_HEADER_TRACK, cur_dir_sec)
            disk[prev_off + 0] = D81_HEADER_TRACK
            disk[prev_off + 1] = target_dir_sec
            cur_dir_sec = target_dir_sec
            _mark_sector_allocated(disk, D81_HEADER_TRACK, cur_dir_sec)
            cur_off = track_sector_to_offset(D81_HEADER_TRACK, cur_dir_sec)
            disk[cur_off + 0] = 0x00
            disk[cur_off + 1] = 0xFF

        payload = bytes(fbytes)
        if not payload:
            first_t, first_s, blocks = 0, 0, 0
        else:
            chunks = [payload[i : i + 254] for i in range(0, len(payload), 254)]
            blocks = len(chunks)
            if alloc_cursor + blocks > len(free_sectors):
                raise ValueError(
                    f"Disk full while writing {fname!r}: need {blocks} sectors, "
                    f"{len(free_sectors) - alloc_cursor} free"
                )
            chain = free_sectors[alloc_cursor : alloc_cursor + blocks]
            alloc_cursor += blocks
            first_t, first_s = chain[0]
            for ci, (t, s) in enumerate(chain):
                _mark_sector_allocated(disk, t, s)
                sec_off = track_sector_to_offset(t, s)
                chunk = chunks[ci]
                if ci + 1 < blocks:
                    nt, ns = chain[ci + 1]
                    disk[sec_off + 0] = nt
                    disk[sec_off + 1] = ns
                    disk[sec_off + 2 : sec_off + 256] = chunk
                else:
                    disk[sec_off + 0] = 0x00
                    disk[sec_off + 1] = len(chunk) + 1
                    disk[sec_off + 2 : sec_off + 2 + len(chunk)] = chunk

        # Write 32-byte directory entry
        slot_off = track_sector_to_offset(D81_HEADER_TRACK, cur_dir_sec) + entry_slot * 32
        disk[slot_off + 2] = 0x80 | (ftype_id & 0x07)  # Closed file
        disk[slot_off + 3] = first_t
        disk[slot_off + 4] = first_s
        disk[slot_off + 5 : slot_off + 21] = ascii_to_petscii(fname, 16, 0xA0)
        disk[slot_off + 30] = blocks & 0xFF
        disk[slot_off + 31] = (blocks >> 8) & 0xFF

    return bytes(disk)


def save_prg_to_d81(
    prg_path: Union[str, Path],
    d81_path: Optional[Union[str, Path]] = None,
    disk_name: Optional[str] = None,
    file_name: Optional[str] = None,
    disk_id: str = "3D",
    *,
    extra_files: Optional[Iterable[Union[str, Path, Tuple[str, bytes], Tuple[str, bytes, str]]]] = None,
    write_cfg: bool = True,
    title_config: Optional[object] = None,
    source_path: Optional[Union[str, Path]] = None,
    manifest_path: Optional[Union[str, Path]] = None,
) -> Path:
    """Package a `.prg` (and optional extra files) into a 1581 `.d81` disk image.

    When ``write_cfg=True`` (default), writes a sibling Firmware 1.2.1 `<stem>.cfg`
    configured with ``Drive Type=1581`` next to the `.d81`.
    """
    src_prg = Path(prg_path).resolve()
    if not src_prg.is_file():
        raise FileNotFoundError(f"PRG file not found: {src_prg}")

    d_name = (disk_name or src_prg.stem.upper())[:16]
    f_name = (file_name or src_prg.stem.upper())[:16]
    out_d81 = Path(d81_path).resolve() if d81_path else src_prg.with_suffix(".d81")

    file_specs: List[Union[Tuple[str, bytes], Tuple[str, bytes, str]]] = [
        (f_name, src_prg.read_bytes(), "PRG")
    ]
    if extra_files:
        for item in extra_files:
            if isinstance(item, (str, Path)):
                ep = Path(item).resolve()
                if not ep.is_file():
                    raise FileNotFoundError(f"Extra D81 file not found: {ep}")
                ext = ep.suffix.lower()
                ftype = "SEQ" if ext in (".seq", ".txt") else ("USR" if ext == ".usr" else "PRG")
                file_specs.append((ep.stem.upper()[:16], ep.read_bytes(), ftype))
            else:
                file_specs.append(item)

    d81_bytes = create_d81(disk_name=d_name, disk_id=disk_id, files=file_specs)
    out_d81.parent.mkdir(parents=True, exist_ok=True)
    out_d81.write_bytes(d81_bytes)

    if write_cfg:
        from .title_config import write_title_config

        write_title_config(
            out_d81,
            config=title_config,  # type: ignore[arg-type]
            source_path=source_path,
            manifest_path=manifest_path,
        )

    return out_d81


def asm_to_d81(
    asm_path: Union[str, Path],
    d81_path: Optional[Union[str, Path]] = None,
    compiler: Optional[object] = None,
    disk_name: Optional[str] = None,
    disk_id: str = "3D",
    assembler: str = "auto",
    write_cfg: bool = True,
) -> Path:
    """Assemble a 6502 source file into PRG, then package into a 1581 `.d81` disk image."""
    from .compiler import CrossCompiler

    src_asm = Path(asm_path).resolve()
    if not src_asm.is_file():
        raise FileNotFoundError(f"Assembly file not found: {src_asm}")

    comp = compiler or CrossCompiler()
    temp_prg = src_asm.with_suffix(".prg")
    comp_res = comp.compile(src_asm, output_prg=temp_prg, assembler=assembler)
    if not comp_res.success or not temp_prg.is_file():
        err = comp_res.error_message or comp_res.stderr or comp_res.stdout
        raise RuntimeError(f"Assembly failed for {src_asm.name}: {err}")

    name = (disk_name or src_asm.stem.upper())[:16]
    out_d81 = Path(d81_path).resolve() if d81_path else src_asm.with_suffix(".d81")
    return save_prg_to_d81(
        temp_prg,
        d81_path=out_d81,
        disk_name=name,
        disk_id=disk_id,
        write_cfg=write_cfg,
        source_path=src_asm,
    )


__all__ = [
    "D81Disk",
    "D81Entry",
    "D81_BAM1_SECTOR",
    "D81_BAM2_SECTOR",
    "D81_FIRST_DIR_SECTOR",
    "D81_HEADER_SECTOR",
    "D81_HEADER_TRACK",
    "D81_MAX_DIR_SECTORS",
    "D81_MAX_FILES",
    "D81_SECTORS_PER_TRACK",
    "D81_SECTOR_SIZE",
    "D81_SIZE",
    "D81_TOTAL_SECTORS",
    "D81_TRACKS",
    "asm_to_d81",
    "create_d81",
    "read_d81",
    "read_d81_file",
    "save_prg_to_d81",
    "track_sector_to_offset",
]
