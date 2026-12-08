import { describe, expect, it } from 'vitest';
import { readdirSync, readFileSync, statSync } from 'node:fs';
import { join, relative } from 'node:path';

const sourceRoot = join(__dirname, '..');

const ignoredPathParts = [
  `${join('i18n', 'locales')}`,
  `${join('styles')}`,
  `${join('test')}`,
];

const ignoredSuffixes = [
  '.test.ts',
  '.test.tsx',
  '.properties',
  '.css',
];

const knownEnglishUiPhrases = [
  'Bot settings',
  'Edit Bot',
  'Current Strategy',
  'OpenClaw Workspace',
  'No active strategy',
  'generate a DSL strategy first',
  'LIVE Execution',
  'Market Source',
  'News Source',
  'Data source',
  'Document',
  'Owner',
  'Writable',
  'Updated',
  'Python strategy source',
  'Trading candlestick chart',
];

function sourceFiles(directory: string): string[] {
  return readdirSync(directory).flatMap(entry => {
    const path = join(directory, entry);
    if (statSync(path).isDirectory()) return sourceFiles(path);
    return [path];
  });
}

function shouldScan(path: string) {
  const relativePath = relative(sourceRoot, path);
  return (
    /\.(ts|tsx)$/.test(path)
    && !ignoredSuffixes.some(suffix => path.endsWith(suffix))
    && !ignoredPathParts.some(part => relativePath.includes(part))
  );
}

describe('i18n hard-coded UI text guard', () => {
  it('keeps obvious CJK and known English UI phrases out of frontend source', () => {
    const offenders = sourceFiles(sourceRoot)
      .filter(shouldScan)
      .flatMap(path => {
        const relativePath = relative(sourceRoot, path);
        const lines = readFileSync(path, 'utf8').split(/\r?\n/);
        return lines.flatMap((line, index) => {
          const problems: string[] = [];
          if (/[\p{Script=Han}\p{Script=Hiragana}\p{Script=Katakana}]/u.test(line)) {
            problems.push('CJK literal');
          }
          knownEnglishUiPhrases.forEach(phrase => {
            const quoted = line.includes(`"${phrase}"`) || line.includes(`'${phrase}'`) || line.includes(`>${phrase}<`);
            if (quoted) problems.push(`English UI literal "${phrase}"`);
          });
          return problems.map(problem => `${relativePath}:${index + 1} ${problem}: ${line.trim()}`);
        });
      });

    expect(offenders).toEqual([]);
  });
});
