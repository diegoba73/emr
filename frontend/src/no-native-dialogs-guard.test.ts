import fs from 'fs';
import path from 'path';

/** Sin alert/confirm/prompt del navegador: usar `confirmar`, `avisar` o toast. */
const PERMITIDO = path.join('components', 'common', 'ConfirmDialog.tsx');

function fuentes(dir: string): string[] {
  return fs.readdirSync(dir, { withFileTypes: true }).flatMap((e) => {
    const ruta = path.join(dir, e.name);
    if (e.isDirectory()) return fuentes(ruta);
    return /\.tsx?$/.test(e.name) && !/\.test\.tsx?$/.test(e.name) ? [ruta] : [];
  });
}

it('ninguna pantalla usa diálogos nativos del navegador', () => {
  const usos = fuentes(__dirname)
    .filter((f) => !f.endsWith(PERMITIDO))
    .filter((f) =>
      /window\.(alert|confirm|prompt)\s*\(|(^|[^\w.'"`])alert\s*\(/m.test(fs.readFileSync(f, 'utf8'))
    )
    .map((f) => path.relative(__dirname, f));
  expect(usos).toEqual([]);
});
