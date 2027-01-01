// Reproduce only the reviewed program delta. Never read account data, config or game saves.
const fs = require("node:fs");
const path = require("node:path");
const crypto = require("node:crypto");
const vm = require("node:vm");
const esbuild = require("esbuild");
const files = require("./files.json");
const bundles = require("./bundles.json");
const assert = require("node:assert/strict");

if (process.argv.length !== 4) throw Error("Usage: node build.cjs <baseline> <new-output-directory>");
const base = fs.realpathSync(process.argv[2]);
const output = path.resolve(process.argv[3]);
assert.equal(esbuild.version, "0.28.1");
assert(!fs.existsSync(output), "Output must be a new directory");
const read = (root, file) => fs.readFileSync(path.join(root, file));
const sha = bytes => crypto.createHash("sha256").update(bytes).digest("hex");
const artifacts = new Map();
const boot = "dist/public/js/boot/";
const index = "dist/public/index.html";

for (const [file, expected] of Object.entries(files)) {
    assert(!file.includes("..") && !file.includes("\\") && /^(backend\/trpg_server|dist\/public|data\/plugins)\//.test(file));
    if (expected.before) assert.equal(sha(read(base, file)), expected.before, "Baseline mismatch in " + file);
    else assert(!fs.existsSync(path.join(base, file)), "Unexpected file " + file);
    if (!file.startsWith(boot)) {
        const bytes = read(__dirname, file.replace(/^dist\//, ""));
        if (file.startsWith("dist/public/art/")) {
            assert.match(file, /^dist\/public\/art\/[a-z]+\.[a-f0-9]{16}\.webp$/);
            assert.equal(file.split(".")[1], sha(bytes).slice(0, 16));
        }
        artifacts.set(file, bytes);
    }
}

// 公共依赖不打入增量包。构建时确认 HTML 的版本与目标程序副本一致。
const versions = [...artifacts.get(index).toString().matchAll(/"(\/(?:assets\/vendor|locales)\/[\w.\/-]+)\?v=([a-f0-9]{16})"/g)];
assert.equal(new Set(versions.map(([, url]) => url)).size, 8);
for (const [, url, hash] of versions) {
    assert(!url.includes(".."));
    const filename = (url.startsWith("/assets/") ? "data" : "dist/public") + url;
    assert.equal(sha(artifacts.get(filename) || read(base, filename)).slice(0, 16), hash, "Static version mismatch " + filename);
}

function asset(key, bytes, ext) {
    const name = boot + key + "." + sha(bytes).slice(0, 16) + "." + ext;
    if (ext === "js") new vm.Script(bytes.toString());
    assert(artifacts.get(index).toString().includes(name.slice("dist/public".length)), "Unreferenced " + name);
    artifacts.set(name, bytes);
}

for (const [key, inputs] of Object.entries(bundles)) {
    const source = inputs.map(file => {
        assert(!file.includes("..") && /^(js|rulesets|data\/tools)\//.test(file));
        const name = "dist/public/" + file;
        return (artifacts.get(name) || read(base, name)).toString("utf8");
    }).join("\n;\n");
    const code = esbuild.transformSync(source, {
        target: "es2022", minify: true, legalComments: "eof", charset: "utf8", treeShaking: false
    }).code;
    asset(key, Buffer.from(code), "js");
}
for (const ext of ["js", "css"]) asset("lobby", read(__dirname, "lobby/lobby." + ext), ext);
artifacts.set(boot + "mist.svg", read(__dirname, "lobby/mist.svg"));
assert.equal(artifacts.size, Object.keys(files).length);
for (const [name, bytes] of artifacts) assert.equal(sha(bytes), files[name]?.after, "Build mismatch " + name);

fs.mkdirSync(output);
for (const [name, bytes] of artifacts) {
    const dest = path.join(output, name);
    fs.mkdirSync(path.dirname(dest), {recursive: true});
    fs.writeFileSync(dest, bytes, { flag: "wx" });
}
console.log("Verified " + artifacts.size + " files");
