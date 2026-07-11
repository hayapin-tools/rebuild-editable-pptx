#!/usr/bin/env node

import fs from "node:fs/promises";
import path from "node:path";
import { createRequire } from "node:module";
import { pathToFileURL } from "node:url";

const SUPPORTED_OBJECT_TYPES = new Set([
  "text",
  "shape",
  "connector",
  "image",
  "table",
]);

const HELP = `Render a validated editable-PPTX manifest with @oai/artifact-tool.

Usage:
  node render_manifest.mjs \\
    --manifest /absolute/path/manifest.json \\
    --output /absolute/path/deck.pptx \\
    --preview-dir /absolute/path/preview \\
    --layout-dir /absolute/path/layout \\
    --inspect /absolute/path/inspect.ndjson

Required:
  --manifest PATH      Manifest JSON described by references/manifest-schema.md.
  --output PATH        Destination .pptx file.

Optional:
  --preview-dir PATH   Per-slide PNG directory. Default: <output-dir>/preview
  --layout-dir PATH    Per-slide layout JSON directory. Default: <output-dir>/layout
  --inspect PATH       Inspect NDJSON file. Default: <output-dir>/inspect.ndjson
  -h, --help           Show this help.

Dependency resolution:
  This script resolves @oai/artifact-tool from the current working directory.
  First initialize an external scratch workspace with the Presentations skill's
  setup_artifact_tool_workspace.mjs helper, then run this script with that
  workspace as cwd. The renderer itself may remain in the installed skill.
`;

function fail(message) {
  throw new Error(message);
}

function parseArgs(argv) {
  const options = {};

  for (let index = 0; index < argv.length; index += 1) {
    const token = argv[index];
    if (token === "--help" || token === "-h") {
      options.help = true;
      continue;
    }

    const key =
      token === "--manifest"
        ? "manifest"
        : token === "--output" || token === "-o"
          ? "output"
          : token === "--preview-dir"
            ? "previewDir"
            : token === "--layout-dir"
              ? "layoutDir"
              : token === "--inspect"
                ? "inspect"
                : null;

    if (!key) {
      fail(`Unknown argument: ${token}`);
    }

    const value = argv[index + 1];
    if (!value || value.startsWith("--")) {
      fail(`${token} requires a path value.`);
    }
    options[key] = value;
    index += 1;
  }

  return options;
}

function resolveOutputPaths(options) {
  if (!options.manifest) {
    fail("--manifest is required.");
  }
  if (!options.output) {
    fail("--output is required.");
  }

  const output = path.resolve(options.output);
  const outputDir = path.dirname(output);
  return {
    manifest: path.resolve(options.manifest),
    output,
    previewDir: path.resolve(options.previewDir ?? path.join(outputDir, "preview")),
    layoutDir: path.resolve(options.layoutDir ?? path.join(outputDir, "layout")),
    inspect: path.resolve(options.inspect ?? path.join(outputDir, "inspect.ndjson")),
  };
}

async function loadArtifactToolFromCwd() {
  const requireFromCwd = createRequire(path.join(process.cwd(), "package.json"));
  let entry;
  try {
    entry = requireFromCwd.resolve("@oai/artifact-tool");
  } catch (error) {
    const detail = error instanceof Error ? error.message : String(error);
    fail(
      "@oai/artifact-tool could not be resolved from the current working " +
        "directory. Initialize an external workspace with " +
        "setup_artifact_tool_workspace.mjs and run this renderer with that " +
        `workspace as cwd. Resolver detail: ${detail}`,
    );
  }

  const artifactTool = await import(pathToFileURL(entry).href);
  for (const exportName of ["Presentation", "PresentationFile"]) {
    if (!artifactTool[exportName]) {
      fail(`@oai/artifact-tool is missing the ${exportName} export.`);
    }
  }
  return artifactTool;
}

function isFiniteNumber(value) {
  return typeof value === "number" && Number.isFinite(value);
}

function requirePositiveNumber(value, label) {
  if (!isFiniteNumber(value) || value <= 0) {
    fail(`${label} must be a positive finite number.`);
  }
}

function validateBbox(bbox, label) {
  if (!bbox || typeof bbox !== "object") {
    fail(`${label}.bbox is required.`);
  }
  for (const key of ["x", "y", "w", "h"]) {
    if (!isFiniteNumber(bbox[key]) || bbox[key] < 0) {
      fail(`${label}.bbox.${key} must be a finite non-negative number.`);
    }
  }
}

function validateManifest(manifest) {
  if (!manifest || typeof manifest !== "object" || Array.isArray(manifest)) {
    fail("Manifest root must be a JSON object.");
  }
  if (manifest.version !== "1.0") {
    fail('Manifest version must be "1.0".');
  }
  if (!Array.isArray(manifest.slides) || manifest.slides.length === 0) {
    fail("Manifest must contain at least one slide.");
  }

  const firstSlide = manifest.slides[0];
  requirePositiveNumber(firstSlide.width, "slides[0].width");
  requirePositiveNumber(firstSlide.height, "slides[0].height");

  manifest.slides.forEach((slide, slideIndex) => {
    const slideLabel = `slides[${slideIndex}]`;
    requirePositiveNumber(slide.width, `${slideLabel}.width`);
    requirePositiveNumber(slide.height, `${slideLabel}.height`);
    if (slide.width !== firstSlide.width || slide.height !== firstSlide.height) {
      fail(
        `${slideLabel} is ${slide.width}x${slide.height}, but PowerPoint uses ` +
          `one deck-wide slide size (${firstSlide.width}x${firstSlide.height}).`,
      );
    }
    if (!Array.isArray(slide.objects)) {
      fail(`${slideLabel}.objects must be an array.`);
    }

    const ids = new Set();
    slide.objects.forEach((object, objectIndex) => {
      const objectLabel = `${slideLabel}.objects[${objectIndex}]`;
      if (!object || typeof object !== "object" || Array.isArray(object)) {
        fail(`${objectLabel} must be an object.`);
      }
      if (typeof object.id !== "string" || object.id.length === 0) {
        fail(`${objectLabel}.id must be a non-empty string.`);
      }
      if (ids.has(object.id)) {
        fail(`${slideLabel} contains duplicate object id: ${object.id}`);
      }
      ids.add(object.id);
      if (!SUPPORTED_OBJECT_TYPES.has(object.type)) {
        fail(`${objectLabel}.type is unsupported: ${object.type}`);
      }
      if (!isFiniteNumber(object.z)) {
        fail(`${objectLabel}.z must be a finite number.`);
      }

      const isBoundConnector =
        object.type === "connector" &&
        (object.from_id !== undefined || object.to_id !== undefined);
      if (isBoundConnector) {
        if (typeof object.from_id !== "string" || typeof object.to_id !== "string") {
          fail(`${objectLabel} must provide both from_id and to_id.`);
        }
      } else {
        validateBbox(object.bbox, objectLabel);
      }
    });
  });
}

function compact(record) {
  return Object.fromEntries(
    Object.entries(record).filter(([, value]) => value !== undefined),
  );
}

function positionFromBbox(bbox, rotation) {
  return compact({
    left: bbox.x,
    top: bbox.y,
    width: bbox.w,
    height: bbox.h,
    rotation,
  });
}

function normalizeLine(line, fallback = {}) {
  if (!line) {
    return {
      style: "solid",
      fill: fallback.fill ?? "none",
      width: fallback.width ?? 0,
    };
  }

  const color = line.color ?? line.fill ?? fallback.fill ?? "#000000";
  const width = line.width ?? fallback.width ?? 1;
  if (line.style === "none" || color === "none" || width === 0) {
    return { style: "solid", fill: "none", width: 0 };
  }
  return {
    style: line.style ?? "solid",
    fill: color,
    width,
  };
}

function textInsets(margin) {
  if (isFiniteNumber(margin)) {
    return { top: margin, right: margin, bottom: margin, left: margin };
  }
  if (margin && typeof margin === "object") {
    return compact({
      top: margin.top,
      right: margin.right,
      bottom: margin.bottom,
      left: margin.left,
    });
  }
  return { top: 0, right: 0, bottom: 0, left: 0 };
}

function setStableName(element, id) {
  element.name = id;
  if (element.name !== id) {
    fail(`artifact-tool did not retain the stable name for object ${id}.`);
  }
  return element;
}

function addText(slide, object) {
  const style = object.style ?? {};
  const shape = slide.shapes.add({
    geometry: "textbox",
    name: object.id,
    position: positionFromBbox(object.bbox, object.rotation),
    fill: "none",
    line: { style: "solid", fill: "none", width: 0 },
  });
  shape.text = object.text ?? "";
  shape.text.style = compact({
    typeface: style.font_family,
    fontSize: style.font_size,
    bold: style.bold,
    italic: style.italic,
    color: style.color,
    alignment: style.align,
    verticalAlignment: style.vertical_align,
    lineSpacing: style.line_spacing,
    wrap: style.wrap === false ? "none" : "square",
    autoFit: "none",
    insets: textInsets(style.margin),
  });
  return setStableName(shape, object.id);
}

function addShape(slide, object) {
  const style = object.style ?? {};
  const shape = slide.shapes.add({
    geometry: object.geometry ?? "rect",
    name: object.id,
    position: positionFromBbox(object.bbox, object.rotation),
    fill: style.fill ?? "none",
    line: normalizeLine(style.line),
    borderRadius: style.radius,
    shadow: style.shadow,
  });
  return setStableName(shape, object.id);
}

function contentTypeForPath(imagePath) {
  const extension = path.extname(imagePath).toLowerCase();
  const contentTypes = {
    ".png": "image/png",
    ".jpg": "image/jpeg",
    ".jpeg": "image/jpeg",
    ".gif": "image/gif",
    ".webp": "image/webp",
    ".svg": "image/svg+xml",
    ".bmp": "image/bmp",
    ".tif": "image/tiff",
    ".tiff": "image/tiff",
  };
  const contentType = contentTypes[extension];
  if (!contentType) {
    fail(`Unsupported image extension for ${imagePath}`);
  }
  return contentType;
}

async function resolveImageSource(object, manifestDir) {
  const hasDataUrl = typeof object.data_url === "string";
  const hasSrc = typeof object.src === "string";
  if (hasDataUrl === hasSrc) {
    fail(`Image ${object.id} must provide exactly one of data_url or src.`);
  }
  if (hasDataUrl) {
    return { dataUrl: object.data_url };
  }

  const imagePath = path.isAbsolute(object.src)
    ? object.src
    : path.resolve(manifestDir, object.src);
  const bytes = await fs.readFile(imagePath);
  const blob = bytes.buffer.slice(
    bytes.byteOffset,
    bytes.byteOffset + bytes.byteLength,
  );
  return { blob, contentType: contentTypeForPath(imagePath) };
}

async function addImage(slide, object, manifestDir) {
  const source = await resolveImageSource(object, manifestDir);
  const image = slide.images.add({
    ...source,
    alt: object.alt ?? object.role ?? object.id,
    fit: object.fit ?? "contain",
    position: positionFromBbox(object.bbox),
    crop: object.crop,
    geometry: object.geometry ?? "rect",
    borderRadius: object.style?.radius,
  });
  setStableName(image, object.id);
  if (isFiniteNumber(object.rotation)) {
    image.rotation = object.rotation;
  }
  return image;
}

function normalizeMerge(merge, tableId) {
  const normalized = {
    startRow: merge.start_row ?? merge.startRow,
    endRow: merge.end_row ?? merge.endRow,
    startColumn: merge.start_column ?? merge.start_col ?? merge.startColumn,
    endColumn: merge.end_column ?? merge.end_col ?? merge.endColumn,
  };
  for (const [key, value] of Object.entries(normalized)) {
    if (!Number.isInteger(value) || value < 0) {
      fail(`Table ${tableId} merge ${key} must be a non-negative integer.`);
    }
  }
  return normalized;
}

function addTable(slide, object) {
  const style = object.style ?? {};
  const bbox = object.bbox;
  const table = slide.tables.add(
    compact({
      rows: object.rows,
      columns: object.columns,
      left: bbox.x,
      top: bbox.y,
      width: bbox.w,
      height: bbox.h,
      values: object.values,
      columnWidths: object.column_widths,
    }),
  );
  setStableName(table, object.id);

  if (Array.isArray(object.row_heights)) {
    object.row_heights.forEach((height, rowIndex) => {
      if (table.rows[rowIndex] && isFiniteNumber(height) && height > 0) {
        table.rows[rowIndex].height = height;
      }
    });
  }

  for (const merge of object.merges ?? []) {
    table.merge(normalizeMerge(merge, object.id));
  }

  const allCells = table.cells.block({
    row: 0,
    column: 0,
    rowCount: object.rows,
    columnCount: object.columns,
  });
  const margin = style.margin ?? 0;
  allCells.assign({
    fill: style.fill ?? "none",
    textStyle: compact({
      typeface: style.font_family,
      fontSize: style.font_size,
      color: style.color,
    }),
    margins: textInsets(margin),
    anchor: "middle",
  });

  if (object.rows > 0 && style.header_fill !== undefined) {
    const header = table.cells.block({
      row: 0,
      column: 0,
      rowCount: 1,
      columnCount: object.columns,
    });
    header.fill = style.header_fill;
    header.textStyle.bold = style.header_bold ?? true;
  }

  if (style.border) {
    const border = normalizeLine(style.border, { width: 1, fill: "#000000" });
    table.borders.outside = border;
    table.borders.inside = border;
  }

  return table;
}

function connectorOptions(object) {
  const style = object.style ?? {};
  return compact({
    kind: object.kind ?? "straight",
    fromSide: object.from_side,
    toSide: object.to_side,
    line: normalizeLine(style.line, { width: 1, fill: "#000000" }),
    // The manifest uses the conventional diagram meaning: `head` is the
    // arrow tip at the destination and `tail` is the source end. artifact-tool
    // exposes the underlying DrawingML naming, where those two ends are
    // reversed for a from -> to connector.
    head: style.tail,
    tail: style.head,
    cap: style.cap,
    join: style.join,
  });
}

function addFreeLine(slide, object) {
  const style = object.style ?? {};
  const needsConnectorEnds =
    style.head !== undefined ||
    style.tail !== undefined ||
    (object.kind !== undefined && object.kind !== "straight");

  if (!needsConnectorEnds) {
    return {
      connector: setStableName(
        slide.shapes.add({
          geometry: "line",
          name: object.id,
          position: positionFromBbox(object.bbox),
          fill: "none",
          line: normalizeLine(style.line, { width: 1, fill: "#000000" }),
        }),
        object.id,
      ),
      anchors: [],
    };
  }

  const { x, y, w, h } = object.bbox;
  const anchorSize = 0.01;
  const fromAnchor = slide.shapes.add({
    geometry: "ellipse",
    name: `${object.id}--from-anchor`,
    position: { left: x, top: y, width: anchorSize, height: anchorSize },
    fill: "none",
    line: { style: "solid", fill: "none", width: 0 },
  });
  const toAnchor = slide.shapes.add({
    geometry: "ellipse",
    name: `${object.id}--to-anchor`,
    position: {
      left: x + w,
      top: y + h,
      width: anchorSize,
      height: anchorSize,
    },
    fill: "none",
    line: { style: "solid", fill: "none", width: 0 },
  });

  const horizontal = Math.abs(w) >= Math.abs(h);
  const options = connectorOptions({
    ...object,
    from_side: horizontal ? "right" : "bottom",
    to_side: horizontal ? "left" : "top",
  });
  const connector = slide.shapes.connect(fromAnchor, toAnchor, options);
  setStableName(connector, object.id);
  return { connector, anchors: [fromAnchor, toAnchor] };
}

function addConnector(slide, object, connectables) {
  if (object.from_id !== undefined || object.to_id !== undefined) {
    const from = connectables.get(object.from_id);
    const to = connectables.get(object.to_id);
    if (!from) {
      fail(`Connector ${object.id} refers to missing endpoint ${object.from_id}.`);
    }
    if (!to) {
      fail(`Connector ${object.id} refers to missing endpoint ${object.to_id}.`);
    }
    const connector = slide.shapes.connect(from, to, connectorOptions(object));
    setStableName(connector, object.id);
    return { connector, anchors: [] };
  }
  return addFreeLine(slide, object);
}

async function addNonConnector(slide, object, manifestDir) {
  switch (object.type) {
    case "text":
      return addText(slide, object);
    case "shape":
      return addShape(slide, object);
    case "image":
      return addImage(slide, object, manifestDir);
    case "table":
      return addTable(slide, object);
    default:
      fail(`Unsupported non-connector type: ${object.type}`);
  }
}

function indexedZOrder(objects, descending = false) {
  return objects
    .map((object, index) => ({ object, index }))
    .sort((left, right) => {
      const zDifference = left.object.z - right.object.z;
      if (zDifference !== 0) {
        return descending ? -zDifference : zDifference;
      }
      return descending ? right.index - left.index : left.index - right.index;
    })
    .map(({ object }) => object);
}

async function buildSlide(presentation, slideManifest, manifestDir) {
  const slide = presentation.slides.add();
  slide.background.fill = slideManifest.background ?? "#FFFFFF";

  const connectables = new Map();
  const nonConnectors = indexedZOrder(
    slideManifest.objects.filter((object) => object.type !== "connector"),
  );
  for (const object of nonConnectors) {
    const element = await addNonConnector(slide, object, manifestDir);
    if (object.type === "shape" || object.type === "text") {
      connectables.set(object.id, element);
    }
  }

  // Endpoint shapes must exist before artifact-tool can bind connectors. Create
  // connectors after the other objects, then send them to the back. Iterating
  // high-z to low-z preserves connector-to-connector z order despite each
  // sendToBack() call.
  const connectors = indexedZOrder(
    slideManifest.objects.filter((object) => object.type === "connector"),
    true,
  );
  for (const object of connectors) {
    const { connector, anchors } = addConnector(slide, object, connectables);
    for (const anchor of anchors) {
      anchor.sendToBack();
      slide.elements.sendToBack(anchor.id);
    }
    connector.sendToBack();
    // Shape.sendToBack() sets the render z-index. The collection operation also
    // reorders the slide element list, which is what the PPTX exporter writes
    // into p:spTree. Use both so previews and the saved PowerPoint agree.
    slide.elements.sendToBack(connector.id);
  }

  return slide;
}

function safeSlideStem(slideId, slideIndex, usedStems) {
  const fallback = `slide-${String(slideIndex + 1).padStart(2, "0")}`;
  const cleaned = String(slideId ?? fallback)
    .normalize("NFKC")
    .replace(/[^A-Za-z0-9._-]+/g, "-")
    .replace(/^-+|-+$/g, "") || fallback;
  let stem = cleaned;
  let suffix = 2;
  while (usedStems.has(stem)) {
    stem = `${cleaned}-${suffix}`;
    suffix += 1;
  }
  usedStems.add(stem);
  return stem;
}

async function writeBlob(filePath, blob) {
  const bytes = new Uint8Array(await blob.arrayBuffer());
  await fs.writeFile(filePath, bytes);
}

async function main() {
  const options = parseArgs(process.argv.slice(2));
  if (options.help) {
    process.stdout.write(HELP);
    return;
  }
  const paths = resolveOutputPaths(options);
  const manifestText = await fs.readFile(paths.manifest, "utf8");
  let manifest;
  try {
    manifest = JSON.parse(manifestText);
  } catch (error) {
    const detail = error instanceof Error ? error.message : String(error);
    fail(`Manifest is not valid JSON: ${detail}`);
  }
  validateManifest(manifest);

  const { Presentation, PresentationFile } = await loadArtifactToolFromCwd();
  const firstSlide = manifest.slides[0];
  const presentation = Presentation.create({
    slideSize: { width: firstSlide.width, height: firstSlide.height },
  });
  const manifestDir = path.dirname(paths.manifest);
  const builtSlides = [];
  for (const slideManifest of manifest.slides) {
    builtSlides.push(
      await buildSlide(presentation, slideManifest, manifestDir),
    );
  }

  await Promise.all([
    fs.mkdir(path.dirname(paths.output), { recursive: true }),
    fs.mkdir(paths.previewDir, { recursive: true }),
    fs.mkdir(paths.layoutDir, { recursive: true }),
    fs.mkdir(path.dirname(paths.inspect), { recursive: true }),
  ]);

  const usedStems = new Set();
  const slideOutputs = [];
  for (let index = 0; index < builtSlides.length; index += 1) {
    const slide = builtSlides[index];
    const slideManifest = manifest.slides[index];
    const stem = safeSlideStem(slideManifest.id, index, usedStems);
    const previewPath = path.join(paths.previewDir, `${stem}.png`);
    const layoutPath = path.join(paths.layoutDir, `${stem}.layout.json`);

    const preview = await presentation.export({
      slide,
      format: "png",
      scale: 1,
    });
    await writeBlob(previewPath, preview);

    const layout = await slide.export({ format: "layout" });
    const layoutText = await layout.text();
    await fs.writeFile(layoutPath, `${layoutText.trimEnd()}\n`, "utf8");
    slideOutputs.push({
      id: slideManifest.id,
      width: slideManifest.width,
      height: slideManifest.height,
      preview: previewPath,
      layout: layoutPath,
    });
  }

  const inspection = await presentation.inspect({
    kind: "slide,textbox,shape,image,table",
    maxChars: 10_000_000,
  });
  await fs.writeFile(
    paths.inspect,
    inspection.ndjson.length > 0
      ? `${inspection.ndjson.trimEnd()}\n`
      : "",
    "utf8",
  );

  const pptx = await PresentationFile.exportPptx(presentation);
  await pptx.save(paths.output);

  process.stdout.write(
    `${JSON.stringify(
      {
        ok: true,
        renderer: "@oai/artifact-tool",
        artifact_tool_entry: createRequire(
          path.join(process.cwd(), "package.json"),
        ).resolve("@oai/artifact-tool"),
        manifest: paths.manifest,
        pptx: paths.output,
        inspect: paths.inspect,
        slides: slideOutputs,
        privacy: {
          contains_local_paths: true,
          sharing:
            "Keep this raw renderer summary private; run sanitize_report.py on a combined QA report before sharing.",
        },
      },
      null,
      2,
    )}\n`,
  );
}

main().catch((error) => {
  const message = error instanceof Error ? error.stack ?? error.message : String(error);
  process.stderr.write(`[render_manifest] ${message}\n`);
  process.exitCode = 1;
});
