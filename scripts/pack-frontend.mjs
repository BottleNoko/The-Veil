// Classic scripts share global bindings. Preserve source order and scope, with
// no module wrapper. Keep the original files usable by tools and development.
import { createHash } from "node:crypto";
import { mkdirSync, readFileSync, writeFileSync } from "node:fs";
import { fileURLToPath } from "node:url";
import path from "node:path";
import { transformSync } from "esbuild";

const root = fileURLToPath(new URL("../dist/public/", import.meta.url));
const read = name => readFileSync(path.join(root, name), "utf8");
const index = path.join(root, "index.html");
mkdirSync(path.join(root, "js/boot"), { recursive: true });

function publish(name, extension, text) {
  const hash = createHash("sha256").update(text).digest("hex").slice(0, 16);
  const file = "js/boot/" + name + "." + hash + "." + extension;
  writeFileSync(path.join(root, file), text);
  return "/" + file;
}

const sections = new Map([
  ["data/tools/diceTool.js", "core"],
  ["js/dice/diceTypes.js", "chat"],
  ["js/rooms.js", "rooms"],
  ["js/themes/contract.js", "shell"],
]);
const effects = { tome: "pattern_tome", cyber: "pattern_cyber_2", abyss: "pattern_coc" };
const bundles = new Map();
const head = [];
const files = [];
let current = "";
let page = read("index.html").replace('href="js/react/main.css"',
  'href="' + publish("main", "css", read("js/react/main.css")) + '"');

// Ignore inert templates (notably KaTeX), and keep upstream vendor files intact.
page = page.replace(/<template\b[^>]*>[\s\S]*?<\/template>|<script src="([^"]+)"><\/script>/g, (tag, src) => {
  if (!src) return tag;
  if (src.startsWith("/assets/vendor/")) {
    head.push('<link rel="preload" as="script" href="' + src + '">');
    return tag;
  }
  if (sections.has(src)) current = sections.get(src);
  const theme = src.match(/^js\/themes\/(tome|cyber|abyss)\//)?.[1];
  const group = theme || current;
  if (!group || !/^(js|data\/tools|rulesets)\//.test(src)) throw new Error("Unmapped script: " + src);
  const text = read(src);
  if (!text.startsWith('"use strict";')) throw new Error("Expected strict classic script: " + src);
  if (!bundles.has(group)) bundles.set(group, []);
  bundles.get(group).push(text);
  files.push(src);
  return files.length === 1 ? "<!-- veil-packs -->" : "";
});
if (files.at(-1) !== "js/main.js" || [...sections.values()].some(name => !bundles.has(name))) {
  throw new Error("Unexpected frontend entry point order");
}

const tags = [];
for (const [name, parts] of bundles) {
  const { code } = transformSync(parts.join("\n;\n"), {
    target: "es2022", minify: true, legalComments: "eof", charset: "utf8", treeShaking: false,
  });
  const src = publish(name, "js", code);
  if (effects[name]) {
    head.push('<meta name="veil-fx-' + effects[name] + '" content="' + src + '">');
  } else {
    head.push('<link rel="preload" as="script" href="' + src + '">');
    tags.push('<script src="' + src + '"></script>');
  }
}
page = page.replace("</head>", head.join("\n    ") + "\n</head>")
  .replace("<!-- veil-packs -->", tags.join("\n    "));
writeFileSync(index, page);
console.log("Packed " + files.length + " classic scripts into " + tags.length + " startup files and " + (bundles.size - tags.length) + " optional themes");
