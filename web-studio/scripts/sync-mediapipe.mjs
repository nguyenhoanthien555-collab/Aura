import fs from 'node:fs';
import path from 'node:path';
import { fileURLToPath } from 'node:url';

const __filename = fileURLToPath(import.meta.url);
const __dirname = path.dirname(__filename);
const STUDIO_ROOT = path.resolve(__dirname, '..');

const SRC_WASM_DIR = path.join(STUDIO_ROOT, 'node_modules', '@mediapipe', 'tasks-vision', 'wasm');
const DEST_DIR = path.join(STUDIO_ROOT, 'public', 'mediapipe');
const DEST_WASM_DIR = path.join(DEST_DIR, 'wasm');
const DEST_MODEL_PATH = path.join(DEST_DIR, 'face_landmarker.task');
const MODEL_URL =
  'https://storage.googleapis.com/mediapipe-models/face_landmarker/face_landmarker/float16/1/face_landmarker.task';

async function main() {
  if (!fs.existsSync(SRC_WASM_DIR)) {
    throw new Error(`MediaPipe WASM source directory not found: ${SRC_WASM_DIR}`);
  }
  fs.mkdirSync(DEST_WASM_DIR, { recursive: true });

  const entries = fs.readdirSync(SRC_WASM_DIR, { withFileTypes: true });
  let copied = 0;
  for (const entry of entries) {
    if (!entry.isFile()) continue;
    const src = path.join(SRC_WASM_DIR, entry.name);
    const dst = path.join(DEST_WASM_DIR, entry.name);
    fs.copyFileSync(src, dst);
    copied += 1;
  }
  console.log(`Synced ${copied} MediaPipe WASM files -> ${DEST_WASM_DIR}`);

  const existingValid =
    fs.existsSync(DEST_MODEL_PATH) && fs.statSync(DEST_MODEL_PATH).size > 1_000_000;
  if (existingValid) {
    const sizeMb = (fs.statSync(DEST_MODEL_PATH).size / (1024 * 1024)).toFixed(2);
    console.log(`Using cached face_landmarker.task (${sizeMb} MB) -> ${DEST_MODEL_PATH}`);
    return;
  }

  console.log(`Downloading face_landmarker.task from ${MODEL_URL}...`);
  const resp = await fetch(MODEL_URL);
  if (!resp.ok) {
    throw new Error(`Failed to download face_landmarker.task: HTTP ${resp.status}`);
  }
  const buf = Buffer.from(await resp.arrayBuffer());
  if (buf.byteLength <= 1_000_000) {
    throw new Error(`Downloaded face_landmarker.task too small (${buf.byteLength} bytes)`);
  }
  fs.writeFileSync(DEST_MODEL_PATH, buf);
  const sizeMb = (buf.byteLength / (1024 * 1024)).toFixed(2);
  console.log(`Saved face_landmarker.task (${sizeMb} MB) -> ${DEST_MODEL_PATH}`);
}

main().catch((err) => {
  console.error(err);
  process.exit(1);
});
