import assert from "node:assert/strict";
import { readFile } from "node:fs/promises";
import test from "node:test";
import vm from "node:vm";
import ts from "typescript";

const source = await readFile(new URL("../src/components/Reader.tsx", import.meta.url), "utf8");
const tree = ts.createSourceFile("Reader.tsx", source, ts.ScriptTarget.Latest, true, ts.ScriptKind.TSX);
const names = ["bookmarkKey", "savedBookmarkFor", "passageDocumentKey"];
const declarations = tree.statements.filter((node) =>
  ts.isFunctionDeclaration(node) && names.includes(node.name?.text));
const context = vm.createContext({});
vm.runInContext(ts.transpileModule(declarations.map((node) => node.getText(tree)).join("\n"), {
  compilerOptions: { target: ts.ScriptTarget.ES2022 },
}).outputText, context);

const whole = { id: "whole", bookId: "book", path: "A/one" };
const section = { id: "section", bookId: "book", path: "A/one#Section" };
const find = (bookmarks, path, byArticle, bookId = "book") =>
  context.savedBookmarkFor(bookmarks, { bookId, path }, byArticle)?.id;

test("a synchronized bookmark is found from every section of its article", () => {
  assert.equal(find([whole], "A/one#Section", true), "whole");
  assert.equal(find([section], "A/one", true), "section");
  assert.equal(find([whole, section], "A/one#Section", true), "section", "an exact match wins");
});

test("only the section is ignored, never the archive, the query or an encoded #", () => {
  assert.equal(find([whole], "A/one#Section", true, "other"), undefined);
  assert.equal(find([whole], "A/one?page=2#Section", true), undefined);
  assert.equal(find([whole], "A/one%23Section", true), undefined);
});

test("without synchronization each section keeps its own bookmark", () => {
  assert.equal(find([whole], "A/one#Section", false), undefined);
  assert.equal(find([whole, section], "A/one#Section", false), "section");
});

test("every bookmark action of the reader uses the same lookup", () => {
  assert.equal(source.match(/savedBookmarkFor\(/g).length, 5);
  assert.doesNotMatch(source, /bookmarkKey\(item\) === /);
  assert.match(source, /path: existing\?\.path \?\? current\.path,/);
});
