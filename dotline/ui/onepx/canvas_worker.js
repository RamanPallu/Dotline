/* Web Worker for heavy 1-Px Line Studio client operations (flood test, tiling, RGBA buffer) */

self.onmessage = function (e) {
  const { id, op, payload } = e.data;
  try {
    if (op === "buildRgba") {
      const { grid, width, height, lineRgb, bgRgb } = payload;
      const rgba = new Uint8ClampedArray(width * height * 4);
      const [lr, lg, lb] = lineRgb || [17, 19, 21];
      const [br, bg, bb] = bgRgb || [255, 255, 255];
      for (let i = 0; i < grid.length; i++) {
        const p = i * 4;
        if (grid[i] > 0) {
          rgba[p] = lr;
          rgba[p + 1] = lg;
          rgba[p + 2] = lb;
        } else {
          rgba[p] = br;
          rgba[p + 1] = bg;
          rgba[p + 2] = bb;
        }
        rgba[p + 3] = 255;
      }
      self.postMessage({ id, ok: true, rgba }, [rgba.buffer]);
      return;
    }

    if (op === "floodFill") {
      const { grid, width, height, seedEnd, seedPick, cadFillMode } = payload;
      const out = new Uint8Array(width * height);
      if (seedEnd < 0 || seedEnd >= width || seedPick < 0 || seedPick >= height || grid[seedPick * width + seedEnd] !== 0) {
        self.postMessage({ id, ok: true, filledPixels: 0, leaked: false, mask: out }, [out.buffer]);
        return;
      }
      const stack = [seedPick * width + seedEnd];
      out[seedPick * width + seedEnd] = 1;
      let leaked = false;
      let count = 0;
      const is8 = cadFillMode === "8-way";
      while (stack.length > 0) {
        const pos = stack.pop();
        count++;
        const x = pos % width;
        const y = (pos - x) / width;
        if (x === 0 || x === width - 1 || y === 0 || y === height - 1) leaked = true;
        const neighbors = [
          x > 0 ? pos - 1 : -1,
          x + 1 < width ? pos + 1 : -1,
          y > 0 ? pos - width : -1,
          y + 1 < height ? pos + width : -1,
        ];
        if (is8) {
          if (x > 0 && y > 0) neighbors.push(pos - width - 1);
          if (x + 1 < width && y > 0) neighbors.push(pos - width + 1);
          if (x > 0 && y + 1 < height) neighbors.push(pos + width - 1);
          if (x + 1 < width && y + 1 < height) neighbors.push(pos + width + 1);
        }
        for (let k = 0; k < neighbors.length; k++) {
          const np = neighbors[k];
          if (np >= 0 && grid[np] === 0 && out[np] === 0) {
            out[np] = 1;
            stack.push(np);
          }
        }
      }
      self.postMessage({ id, ok: true, filledPixels: count, leaked, mask: out }, [out.buffer]);
      return;
    }
  } catch (err) {
    self.postMessage({ id, ok: false, error: String(err) });
  }
};
