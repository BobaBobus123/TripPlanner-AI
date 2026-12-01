import { mkdir, writeFile } from "node:fs/promises";
import { dirname, resolve } from "node:path";
import { fileURLToPath } from "node:url";
import autoprefixer from "autoprefixer";
import postcss from "postcss";
import { compile } from "sass";
import tailwindcss from "tailwindcss";

const projectRoot = resolve(dirname(fileURLToPath(import.meta.url)), "..");
const sourcePath = resolve(projectRoot, "frontend", "styles.scss");
const outputPath = resolve(projectRoot, "tripplanner", "static", "css", "styles.css");
const configPath = resolve(projectRoot, "tailwind.config.cjs");
const sassOutput = compile(sourcePath, { style: "compressed" }).css;
const cssOutput = await postcss([
  tailwindcss(configPath),
  autoprefixer,
]).process(sassOutput, { from: sourcePath, to: outputPath });

await mkdir(dirname(outputPath), { recursive: true });
await writeFile(outputPath, cssOutput.css);
console.log(`Built ${outputPath}`);
