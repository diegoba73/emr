import test from 'node:test';
import assert from 'node:assert/strict';
import { readFile } from 'node:fs/promises';
import ts from 'typescript';
async function source(path) {
  const text = await readFile(new URL(path, import.meta.url), 'utf8');
  const { outputText } = ts.transpileModule(text, { compilerOptions: { module: ts.ModuleKind.ESNext, target: ts.ScriptTarget.ES2022 } });
  return import('data:text/javascript;base64,' + Buffer.from(outputText).toString('base64'));
}
const f = await source('../src/lib/finanzas.ts');
const { destinoNotificacion } = await source('../src/lib/avisoDestino.ts');

test('importes del servidor, con signo', () => {
  assert.equal(f.pesosFirmados('1234567.5'), '$ 1.234.567,50');
  assert.equal(f.pesosFirmados('-50.00'), '-$ 50,00');
  assert.equal(f.pesosFirmados('abc'), '—');
});
test('fecha argentina y períodos', () => {
  assert.equal(f.hoyArg(Date.parse('2026-12-23T01:30:00Z')), '2026-12-22');
  assert.equal(f.moverFecha('2026-12-31', 'DIA', 1), '2027-01-01');
  assert.equal(f.moverFecha('2026-01-31', 'MES', 1), '2026-02-01');
  assert.equal(f.esFuturo('2026-12-31', 'MES', '2026-12-22'), false);
  assert.equal(f.esFuturo('2026-12-23', 'DIA', '2026-12-22'), true);
});
test('importe tipeado', () => {
  assert.equal(f.importeTipeado(' 50,5 '), '50.5');
  for (const v of ['', '0', '-1', '1e3', '1.234,5']) assert.equal(f.importeTipeado(v), null);
});
test('avisos de devolución abren solo su pantalla y rol', () => {
  const ctx = { clinicCode: 'x', rol: 'paciente', puedeVerificar: false };
  const d = (tipo) => ({ tipo, institucion: 'x', reserva_id: 3 });
  assert.deepEqual(destinoNotificacion(d('reserva_cbu_turno_cancelado'), ctx), { tipo: 'mis_pagos' });
  assert.equal(destinoNotificacion(d('reserva_cbu_devolucion_pedida'), ctx), null);
  assert.deepEqual(destinoNotificacion(d('reserva_cbu_devolucion_pedida'), { ...ctx, rol: 'medico', puedeVerificar: true }), { tipo: 'verificacion' });
});
