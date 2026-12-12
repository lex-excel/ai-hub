import { open, type FileHandle } from 'node:fs/promises';
import { LineBuffer, warnOversizedLine } from '../tail';

const HEAD_BYTES = 256;
const CHUNK_BYTES = 8 * 1024 * 1024;

async function readAt(file: FileHandle, length: number, position: number): Promise<Buffer> {
  const buffer = Buffer.allocUnsafe(length);
  if (!length) return buffer;
  const { bytesRead } = await file.read(buffer, 0, length, position);
  return buffer.subarray(0, bytesRead);
}

/** Incremental JSONL reading with one asynchronous open per batch. */
export class RolloutTail {
  private offset = 0;
  private ino?: number;
  private birthtimeMs = 0;
  private mtimeMs = 0;
  private head: Buffer = Buffer.alloc(0);
  private readonly pending = new LineBuffer();

  constructor(
    private readonly path: string,
    private readonly initialBytes: number,
  ) {}

  async read(): Promise<{ lines: string[]; more: boolean; reset: boolean } | undefined> {
    const file = await open(this.path, 'r').catch((err: NodeJS.ErrnoException) => {
      if (err.code !== 'ENOENT') throw err;
    });
    if (!file) return;
    try {
      const { ino, size, birthtimeMs, mtimeMs } = await file.stat();
      const firstRead = this.ino === undefined;
      const changed = birthtimeMs !== this.birthtimeMs || mtimeMs !== this.mtimeMs;
      const head = firstRead || changed || ino !== this.ino || size < this.offset
        ? await readAt(file, Math.min(size, HEAD_BYTES), 0)
        : this.head;
      const replaced = !firstRead && (ino !== this.ino || size < this.offset
        || !head.subarray(0, this.head.length).equals(this.head));

      if (firstRead || replaced) {
        this.offset = await this.tailStart(file, size);
        this.pending.reset();
      }
      this.ino = ino;
      this.birthtimeMs = birthtimeMs;
      this.mtimeMs = mtimeMs;
      this.head = head;

      const length = Math.min(size - this.offset, CHUNK_BYTES);
      if (!length) return { lines: [], more: false, reset: replaced };
      const chunk = await readAt(file, length, this.offset);
      this.offset += chunk.length;
      const { lines, discarded } = this.pending.push(chunk);
      if (discarded) warnOversizedLine(this.path);
      return {
        lines: lines.map((line) => line.toString('utf8').replace(/\r$/, '')).filter((line) => line.trim()),
        more: chunk.length > 0 && this.offset < size,
        reset: replaced,
      };
    } finally {
      await file.close();
    }
  }

  private async tailStart(file: FileHandle, size: number): Promise<number> {
    if (size <= this.initialBytes) return 0;
    let position = size - this.initialBytes - 1;
    while (position < size) {
      const chunk = await readAt(file, Math.min(64 * 1024, size - position), position);
      if (!chunk.length) break;
      const newline = chunk.indexOf(0x0a);
      if (newline !== -1) return position + newline + 1;
      position += chunk.length;
    }
    return size;
  }
}
