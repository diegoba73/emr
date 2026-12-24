import test from 'node:test';
import assert from 'node:assert/strict';
import { readFile } from 'node:fs/promises';
import ts from 'typescript';
async function source(path) {
 const text = await readFile(new URL(path, import.meta.url), 'utf8');
 const { outputText } = ts.transpileModule(text, { compilerOptions: { module: ts.ModuleKind.ESNext, target: ts.ScriptTarget.ES2022 } });
 return import('data:text/javascript;base64,' + Buffer.from(outputText).toString('base64'));
}
const { createClient, ApiError } = await source('../src/lib/client.ts');
const { monthCells, notificationTurnoId } = await source('../src/lib/calendar.ts');
test('calendar Monday first and leap day',()=>{
 const cells=monthCells(new Date(2024,1,1));
 assert.equal(cells[0],null);assert.equal(cells[3],'2024-02-01');
 assert.ok(cells.includes('2024-02-29'));assert.equal(cells.length%7,0);
});
test('notification cannot supply arbitrary routes',()=>{
 for(const id of ['https://host','../admin',0,-1,{},'1/2']) assert.equal(notificationTurnoId({turno_id:id}),null);
 assert.equal(notificationTurnoId({turno_id:12}),'12');
});
test('credentials only go to configured HTTPS API',async()=>{
 let calls=0;
 const fetcher=async(url,options)=>{
  calls++;assert.equal(url,'https://example.test/api/movil/me/');
  assert.equal(options?.headers.Authorization,'Bearer token');
  return new Response(JSON.stringify({id:1}),{status:200});
 };
 const client=createClient('https://example.test/api/movil',()=> 'token',()=>{},fetcher);
 assert.deepEqual(await client('/me/'),{id:1});
 await assert.rejects(client('//evil.test'),ApiError);assert.equal(calls,1);
 await assert.rejects(createClient('http://example.test',()=>null,()=>{},fetcher)('/me/'),ApiError);
});
test('401 invalidates session without retrying mutations',async()=>{
 let calls=0;let expired=false;
 const client=createClient('https://example.test',()=> 'token',()=>{expired=true;},async()=>{
  calls++;return new Response('{}',{status:401});
 });
 await assert.rejects(client('/turnos/','POST',{}),ApiError);
 assert.equal(calls,1);assert.equal(expired,true);
});
test('transport failure asks to retry without turnos-specific copy',async()=>{
 let calls=0;
 const client=createClient('https://example.test',()=>null,()=>{},async()=>{calls++;throw new Error('offline');});
 await assert.rejects(client('/turnos/','POST',{}),/Verificá tu conexión/);
 await assert.rejects(client('/informes/1/pdf/'),/Verificá tu conexión/);
 assert.equal(calls,2);
});
test('404 prefers API detail and stays resource-agnostic',async()=>{
 const client=createClient('https://example.test',()=>null,()=>{},async(url)=>{
  if(String(url).includes('/informes/')) {
   return new Response(JSON.stringify({detail:'Informe no encontrado.'}),{status:404});
  }
  return new Response('{}',{status:404});
 });
 await assert.rejects(client('/informes/9/pdf/?format=base64'),/Informe no encontrado/);
 await assert.rejects(client('/turnos/9/'),/No se encontró lo solicitado/);
});
test('validation errors surface server details instead of the generic label',async()=>{
 const client=createClient('https://example.test',()=>null,()=>{},async()=>new Response(JSON.stringify({
  error:'Error de validación',
  details:{password:['La contraseña es demasiado corta.','La contraseña está formada completamente por dígitos.'],fecha_nacimiento:['Fecha con formato erróneo.']},
 }),{status:400}));
 const err=await client('/auth/register/','POST',{}).catch((e)=>e);
 assert.ok(err instanceof ApiError);
 assert.doesNotMatch(err.message,/^Error de validación$/);
 assert.match(err.message,/demasiado corta/);
 assert.match(err.fields.password,/dígitos/);
 assert.equal(err.fields.fecha_nacimiento,'Fecha con formato erróneo.');
 const plain=createClient('https://example.test',()=>null,()=>{},async()=>new Response(JSON.stringify({dni:['DNI inválido.']}),{status:400}));
 const err2=await plain('/x/','POST',{}).catch((e)=>e);
 assert.equal(err2.message,'DNI inválido.');assert.equal(err2.fields.dni,'DNI inválido.');
});
const { formatFechaInput, fechaInputAIso } = await source('../src/utils/dateFieldFormat.ts');
test('birth date typed as DD/MM/AAAA is sent as ISO and rejects impossible dates',()=>{
 assert.equal(formatFechaInput('15031980'),'15/03/1980');
 assert.equal(formatFechaInput('1503'),'15/03');
 assert.equal(fechaInputAIso('15/03/1980'),'1980-03-15');
 assert.equal(fechaInputAIso('31/02/1980'),'');
 assert.equal(fechaInputAIso('1980-03-15'),'');
 assert.equal(fechaInputAIso('01/01/2999'),'');
});
test('local HTTP requires explicit opt-in and only accepts private IPv4',async()=>{
 const fetcher=async()=>new Response('{}',{status:200});
 for(const base of ['http://192.168.1.94:8000/api/movil','http://10.0.0.2:8000/api/movil']) {
  await assert.rejects(createClient(base,()=>null,()=>{},fetcher)('/me/'),ApiError);
  assert.deepEqual(await createClient(base,()=>null,()=>{},fetcher,true)('/me/'),{});
 }
 for(const base of ['http://example.com/api','http://8.8.8.8/api','http://192.168.1.94.evil.test/api']) {
  await assert.rejects(createClient(base,()=>null,()=>{},fetcher,true)('/me/'),ApiError);
 }
});
const {deriveKioscoAnuncioUrlFromApi,resolveKioscoAnuncioUrl}=await source('../src/lib/kiosco.ts');
test('kiosco anuncio URL derives from LAN API and honors backend value',()=>{
 assert.equal(
  deriveKioscoAnuncioUrlFromApi('http://192.168.1.94:8000/api/movil'),
  'http://192.168.1.94:3000/kiosco-recepcion'
 );
 assert.equal(deriveKioscoAnuncioUrlFromApi('https://emr.example.com:8080/api/movil'),'');
 assert.equal(
  resolveKioscoAnuncioUrl('http://10.0.0.5:3000/kiosco-recepcion'),
  'http://10.0.0.5:3000/kiosco-recepcion'
 );
 assert.equal(
  resolveKioscoAnuncioUrl('http://10.0.0.5:3000'),
  'http://10.0.0.5:3000/kiosco-recepcion'
 );
});
const {parseClinics,findClinic}=await source('../src/lib/clinics.ts');
test('clinic codes resolve only registered HTTPS endpoints',()=>{
 const list=parseClinics(JSON.stringify([{code:'ICPL',name:'ICPL',apiUrl:'https://clinic.test/api/movil/'}]));
 assert.equal(findClinic(list,' icpl ').apiUrl,'https://clinic.test/api/movil');
 assert.equal(findClinic(list,'https://evil.test'),null);
 assert.throws(()=>parseClinics(JSON.stringify([{code:'A1',name:'A',apiUrl:'http://clinic.test/api'}])));
 assert.throws(()=>parseClinics(JSON.stringify([...list,...list])));
 assert.throws(()=>parseClinics(JSON.stringify([{code:'A1',name:'A',apiUrl:'https://user:pass@clinic.test/api'}])));
});
test('local clinic endpoints require explicit development mode',()=>{
 const raw=JSON.stringify([{code:'ICPL',name:'Local',apiUrl:'http://192.168.1.94:8000/api/movil'}]);
 assert.throws(()=>parseClinics(raw));
 assert.equal(parseClinics(raw,true).length,1);
});
test('institution switch never sends the previous bearer to the new endpoint',async()=>{
 const encode=(text)=>'data:text/javascript;base64,'+Buffer.from(text).toString('base64');
 const compile=(text)=>ts.transpileModule(text,{compilerOptions:{module:ts.ModuleKind.ESNext,target:ts.ScriptTarget.ES2022}}).outputText;
 const clientModule=encode(compile(await readFile(new URL('../src/lib/client.ts',import.meta.url),'utf8')));
 const apiText=compile(await readFile(new URL('../src/lib/api.ts',import.meta.url),'utf8')).replace("'./client'",JSON.stringify(clientModule));
 const originalFetch=globalThis.fetch;
 globalThis.__DEV__=false;
 const calls=[];let finish;
 globalThis.fetch=async(url,options)=>{
  calls.push({url,headers:options.headers});
  if(url.includes('/slow/')) return new Promise(resolve=>{finish=resolve;});
  return new Response('{}',{status:200});
 };
 try {
  const module=await import(encode(apiText));
  let unauthorized=0;module.onUnauthorized(()=>{unauthorized++;});
  module.setInstitution('https://a.test/api');module.setToken('token-A');
  const stale=module.api('/slow/');
  module.setInstitution('https://b.test/api');
  await module.api('/login/','POST',{});
  assert.equal(calls[1].headers.Authorization,undefined);
  module.setToken('token-B');
  finish(new Response('{}',{status:401}));
  await assert.rejects(stale);
  assert.equal(unauthorized,0);
  await module.api('/me/');
  assert.equal(calls[2].headers.Authorization,'Bearer token-B');
  assert.equal(calls[2].url,'https://b.test/api/me/');
 } finally {globalThis.fetch=originalFetch;delete globalThis.__DEV__;}
});

test('push registration is discarded if the session changes while waiting for the Expo token',async()=>{
 const encode=(text)=>'data:text/javascript;base64,'+Buffer.from(text).toString('base64');
 const compile=(text)=>ts.transpileModule(text,{compilerOptions:{module:ts.ModuleKind.ESNext,target:ts.ScriptTarget.ES2022}}).outputText;
 const clientModule=encode(compile(await readFile(new URL('../src/lib/client.ts',import.meta.url),'utf8')));
 const apiText=compile(await readFile(new URL('../src/lib/api.ts',import.meta.url),'utf8')).replace("'./client'",JSON.stringify(clientModule));
 const reg=await source('../src/lib/avisoRegistroPush.ts');
 globalThis.__DEV__=false;
 try {
  const m=await import(encode(apiText+'\n//push-'+Math.random()));
  const escenario=async(cambio)=>{
   m.setInstitution('https://a.test/api');m.setToken('token-A');
   const enviados=[];let entregar;
   const pendiente=reg.registrarDispositivoPush({
    vigente:m.capturarVigenciaSesion(),
    obtenerToken:()=>new Promise(r=>{entregar=r;}),
    enviar:async(t)=>{enviados.push(t);return {servicio_activo:true};},
   });
   cambio();
   entregar('ExponentPushToken[fake]');
   await assert.rejects(pendiente,(e)=>e instanceof reg.RegistroPushSesionCambiada&&!/token-|Exponent/.test(e.message));
   assert.deepEqual(enviados,[]);
  };
  // Otra cuenta en la misma clínica.
  await escenario(()=>{m.setToken(null);m.setToken('token-B');});
  // Logout y vuelta al mismo usuario/token: sigue sin consentimiento vigente.
  await escenario(()=>{m.setToken(null);m.setToken('token-A');});
  // Cambio de institución y regreso a la anterior con el token guardado.
  await escenario(()=>{m.setInstitution('https://b.test/api');m.setInstitution('https://a.test/api');m.setToken('token-A');});
  // Solo logout.
  await escenario(()=>{m.setToken(null);});

  // Sin sesión iniciada no se registra nada.
  m.setInstitution('https://a.test/api');
  let pedidos=0;
  await assert.rejects(reg.registrarDispositivoPush({vigente:m.capturarVigenciaSesion(),obtenerToken:async()=>{pedidos++;return 'x';},enviar:async()=>({})}),reg.RegistroPushSesionCambiada);
  assert.equal(pedidos,0);

  // Cambio durante el POST: no se informa éxito a la sesión nueva.
  m.setToken('token-A');
  let terminarPost;const enviadosPost=[];
  const enPost=reg.registrarDispositivoPush({
   vigente:m.capturarVigenciaSesion(),
   obtenerToken:async()=>'ExponentPushToken[fake]',
   enviar:(t)=>{enviadosPost.push(t);return new Promise(r=>{terminarPost=r;});},
  });
  await new Promise(r=>setTimeout(r,0));
  assert.deepEqual(enviadosPost,['ExponentPushToken[fake]']);
  m.setToken(null);m.setToken('token-B');
  terminarPost({servicio_activo:true});
  await assert.rejects(enPost,reg.RegistroPushSesionCambiada);

  // Caso correcto: misma sesión de punta a punta, un único POST.
  m.setToken('token-A');
  let entregarOk;const enviadosOk=[];
  const ok=reg.registrarDispositivoPush({
   vigente:m.capturarVigenciaSesion(),
   obtenerToken:()=>new Promise(r=>{entregarOk=r;}),
   enviar:async(t)=>{enviadosOk.push(t);return {servicio_activo:true};},
  });
  await new Promise(r=>setTimeout(r,5));
  entregarOk('ExponentPushToken[fake]');
  assert.deepEqual(await ok,{servicioActivo:true});
  assert.deepEqual(enviadosOk,['ExponentPushToken[fake]']);
 } finally {delete globalThis.__DEV__;}
});
test('push registration wires session guard into enableReminders',async()=>{
 const text=await readFile(new URL('../src/lib/notifications.ts',import.meta.url),'utf8');
 const cuerpo=text.slice(text.indexOf('export async function enableReminders'),text.indexOf('export async function tryEnablePushSilent'));
 // La vigencia se captura antes de la primera espera y el POST solo pasa por el registro protegido.
 assert.ok(cuerpo.indexOf('capturarVigenciaSesion()')<cuerpo.indexOf('await '));
 assert.equal((cuerpo.match(/'\/push\/'/g)||[]).length,1);
 assert.ok(cuerpo.indexOf("'/push/'")>cuerpo.indexOf('registrarDispositivoPush('));
 assert.ok(!/console\.|token-/.test(cuerpo));
});

const {pushErrorMessage}=await source('../src/lib/pushErrors.ts');
test('push errors hide Firebase technical text from patients',()=>{
 assert.match(
  pushErrorMessage(new Error('Default FirebaseApp is not initialized in this process net.sytes.emr.synesismovil')),
  /no están configurados|seguir usando/i
 );
 assert.match(
  pushErrorMessage(new Error('Unable to get Firebase Messaging instance')),
  /no están configurados|seguir usando/i
 );
 assert.match(
  pushErrorMessage(new Error('Para recibir llamados y recordatorios, habilitá las notificaciones en los ajustes del celular.')),
  /habilitá las notificaciones/i
 );
 assert.match(pushErrorMessage({}), /No se pudieron activar/i);
});
const { turnoMananaSinRespuesta } = await source('../src/lib/turnoManana.ts');
test('pregunta asistencia solo por el turno de mañana sin respuesta',()=>{
 const now=new Date(2026,11,31,9,0).getTime();
 const turno=(id,dia,hora,extra={})=>({id,estado:'CONFIRMADO',tipo:'CONSULTA',asistencia_confirmada_en:null,
  requiere_aceptacion_paciente:false,fecha_hora_inicio:new Date(2026,11,dia,hora).toISOString(),...extra});
 const pregunta=(...t)=>turnoMananaSinRespuesta(t,now)?.id;
 assert.equal(pregunta(turno(1,31,18),turno(2,33,8)),undefined);
 assert.equal(pregunta(turno(1,32,23),turno(2,32,0)),2);
 assert.equal(pregunta(turno(1,32,10,{estado:'RESERVADO'})),1);
 assert.equal(pregunta(turno(1,32,10,{estado:'RESERVADO',tipo:'ESTUDIO'})),undefined);
 assert.equal(pregunta(turno(1,32,10,{estado:'CANCELADO'})),undefined);
 assert.equal(pregunta(turno(1,32,10,{asistencia_confirmada_en:'2026-12-30T10:00:00Z'})),undefined);
 assert.equal(pregunta(turno(1,32,10,{requiere_aceptacion_paciente:true})),undefined);
});
const tp = await source('../src/lib/turnoPaciente.ts');
const { estadoTurno } = await source('../src/lib/turnoEstado.ts');
const turnoP=(extra={})=>({id:1,estado:'CONFIRMADO',tipo:'CONSULTA',fecha_hora_inicio:'2027-03-15T10:00:00-03:00',
 puede_reprogramar:true,reprogramar_hasta:'2027-03-12T14:00:00-03:00',motivo_bloqueo_reprogramar:null,...extra});
test('reprogramar se oculta a las 14:00:01 del límite aunque no cambie la revisión',()=>{
 const t=turnoP();
 const lim=new Date('2027-03-12T14:00:00-03:00').getTime();
 assert.equal(tp.puedeReprogramarAhora(t,lim-1000),true);
 assert.equal(tp.puedeReprogramarAhora(t,lim),true);
 assert.equal(tp.puedeReprogramarAhora(t,lim+900),true);
 assert.equal(tp.puedeReprogramarAhora(t,lim+1000),false);
 assert.equal(tp.puedeReprogramarAhora(turnoP({reprogramar_hasta:null}),lim+10**9),true);
 assert.equal(tp.puedeReprogramarAhora(turnoP({puede_reprogramar:false}),lim-1000),false);
 assert.equal(tp.puedeReprogramarAhora(turnoP({estado_presentacion:'EN_ATENCION'}),lim-1000),false);
 assert.equal(tp.formatoLimite('2027-03-12T14:00:00-03:00'),'12/03/2027 a las 14:00');
 assert.match(tp.textoPlazoReprogramacion(t,lim),/una sola vez.*12\/03\/2027 a las 14:00/);
 assert.match(tp.textoPlazoReprogramacion(t,lim+1000),/venció el 12\/03\/2027/);
 assert.equal(tp.textoPlazoReprogramacion(turnoP({reprogramar_hasta:null}),lim),'');
});
test('en atención sigue vigente pasado el horario y realizado no',()=>{
 const despues=new Date('2027-03-15T12:00:00-03:00').getTime();
 assert.equal(tp.turnoVigente(turnoP({estado_presentacion:'EN_ATENCION'}),despues),true);
 assert.equal(tp.turnoVigente(turnoP({estado_presentacion:'REALIZADO'}),despues-10**8),false);
 assert.equal(tp.turnoVigente(turnoP(),despues),false);
 assert.equal(tp.turnoVigente(turnoP(),despues-10**8),true);
 assert.equal(tp.consultaCerrada(turnoP({estado_presentacion:'EN_ATENCION'})),true);
 assert.equal(tp.consultaCerrada(turnoP({estado_presentacion:'CONFIRMADO'})),false);
 assert.equal(tp.estadoVisible(turnoP({estado:'REALIZADO'})),'REALIZADO');
 assert.equal(estadoTurno(turnoP({estado_presentacion:'EN_ATENCION'})).label,'En atención');
 assert.equal(estadoTurno(turnoP({estado:'REALIZADO',estado_presentacion:'CONFIRMADO'})).label,estadoTurno(turnoP()).label);
});
test('plazo vencido, mismo instante y vencimientos para refrescar sin revisión',()=>{
 const lim='2027-03-12T14:00:00-03:00';
 const ms=new Date(lim).getTime();
 assert.equal(tp.plazoVencido(lim,ms),false);
 assert.equal(tp.plazoVencido(lim,ms+999),false);
 assert.equal(tp.plazoVencido(lim,ms+1000),true);
 assert.equal(tp.plazoVencido(null,ms+10**9),false);
 assert.equal(tp.mismoInstante('2027-03-15T10:00:00-03:00','2027-03-15T13:00:00Z'),true);
 assert.equal(tp.mismoInstante('2027-03-15T10:00:00-03:00','2027-03-15T10:20:00-03:00'),false);
 assert.equal(tp.mismoInstante('x','2027-03-15T13:00:00Z'),false);
 assert.deepEqual(tp.vencimientosReprogramacion([turnoP(),turnoP({reprogramar_hasta:null}),null]),[ms+1000]);
});
test('anuncio por turno: el código de A no se muestra en B ni si A ya está en atención',()=>{
 const a=turnoP({id:10}),b=turnoP({id:11});
 const rec={turno_hoy_id:11,puedo_estoy_en_sala:true,lab:null,
  estoy_en_sala:{ok:true,modo:'turno',mensaje:'',llegada_id:1,turno_id:10,codigo_llamado:'A01',tipo_actividad:'CONSULTA'},
  turnos_estoy_en_sala:[
   {turno_id:10,tipo_actividad:'CONSULTA',en_ventana:true,puedo_estoy_en_sala:false,anunciado:true,codigo_llamado:'A01'},
   {turno_id:11,tipo_actividad:'CONSULTA',en_ventana:true,puedo_estoy_en_sala:true,anunciado:false,codigo_llamado:''}]};
 assert.deepEqual(tp.anuncioDeTurno(rec,a),{anunciado:true,codigo:'A01',esperaLlamado:true});
 assert.deepEqual(tp.anuncioDeTurno(rec,b),{anunciado:false,codigo:'',esperaLlamado:false});
 // Servidor previo sin lista por turno: solo si estoy_en_sala.turno_id coincide.
 const viejo={...rec,turnos_estoy_en_sala:undefined};
 assert.equal(tp.anuncioDeTurno(viejo,b).codigo,'');
 assert.equal(tp.anuncioDeTurno(viejo,a).codigo,'A01');
 // A ya pasó con el médico: sin «esperá el llamado» ni código.
 const enCurso={...rec,turnos_estoy_en_sala:[{...rec.turnos_estoy_en_sala[0],en_curso:true},rec.turnos_estoy_en_sala[1]]};
 assert.deepEqual(tp.anuncioDeTurno(enCurso,a),{anunciado:true,codigo:'',esperaLlamado:false});
 assert.equal(tp.anuncioDeTurno(rec,turnoP({id:10,estado_presentacion:'EN_ATENCION'})).esperaLlamado,false);
 assert.equal(tp.anuncioDeTurno(null,a).esperaLlamado,false);
});
test('pregunta de asistencia ignora consultas en curso o realizadas',()=>{
 const now=new Date(2026,11,31,9,0).getTime();
 const t=(extra)=>({id:1,estado:'CONFIRMADO',tipo:'CONSULTA',asistencia_confirmada_en:null,requiere_aceptacion_paciente:false,
  fecha_hora_inicio:new Date(2026,11,32,10).toISOString(),...extra});
 assert.equal(turnoMananaSinRespuesta([t({estado_presentacion:'EN_ATENCION'})],now),undefined);
 assert.equal(turnoMananaSinRespuesta([t({estado_presentacion:'REALIZADO'})],now),undefined);
 assert.equal(turnoMananaSinRespuesta([t({estado_presentacion:'CONFIRMADO'})],now)?.id,1);
});
test('especialidades ocupadas solo con consultas vigentes e id informado',()=>{
 const antes=new Date('2027-03-01T09:00:00-03:00').getTime();
 const occ=tp.especialidadesOcupadas([
  turnoP({id:1,medico_especialidad_id:3}),
  turnoP({id:2,medico_especialidad_id:4,estado:'CANCELADO'}),
  turnoP({id:3,medico_especialidad_id:5,tipo:'ESTUDIO'}),
  turnoP({id:4,medico_especialidad_id:6,fecha_hora_inicio:'2027-02-01T10:00:00-03:00'}),
  turnoP({id:5}),
 ],antes);
 assert.deepEqual([...occ],[3]);
 assert.equal(tp.medicoEnEspecialidadOcupada({id:9,especialidad_id:3},occ),true);
 assert.equal(tp.medicoEnEspecialidadOcupada({id:9,especialidad_id:null},occ),false);
});
const tr = await source('../src/lib/turnoReserva.ts');
test('modo de reserva: servidor anterior o sin cobro conserva la reserva actual',()=>{
 for(const perfil of [null,undefined,{},{reserva_consulta:null},{reserva_consulta:{modo:'SIN_COBRO',disponible:true,mensaje:''}}]){
  assert.deepEqual(tr.decisionReservaConsulta(perfil),{tipo:'actual'});
  assert.equal(tr.puedeSacarTurnoNuevo(perfil),true);
 }
});
test('modo pago total: no ofrece alta ni POST y usa el aviso del servidor sin datos técnicos',()=>{
 const srv={reserva_consulta:{modo:'PARTICULAR_PAGO_TOTAL',disponible:false,mensaje:'Mensaje del servidor.'}};
 assert.deepEqual(tr.decisionReservaConsulta(srv),{tipo:'pago_no_disponible',mensaje:'Mensaje del servidor.'});
 assert.equal(tr.puedeSacarTurnoNuevo(srv),false);
 // Aunque el servidor ya integre el cobro, esta versión de la app no cobra: tampoco ofrece el alta.
 assert.equal(tr.puedeSacarTurnoNuevo({reserva_consulta:{modo:'PARTICULAR_PAGO_TOTAL',disponible:true}}),false);
 const sinMsg=tr.decisionReservaConsulta({reserva_consulta:{modo:'PARTICULAR_PAGO_TOTAL',disponible:false}});
 assert.equal(sinMsg.mensaje,tr.MSG_RESERVA_PAGO_NO_DISPONIBLE);
 assert.match(sinMsg.mensaje,/pago total/);assert.match(sinMsg.mensaje,/secretaría/);
 assert.doesNotMatch(sinMsg.mensaje,/obra social|recepción|MOBILE_|flag|\$/i);
 assert.equal(tr.puedeSacarTurnoNuevo({reserva_consulta:{modo:'DESCONOCIDO',disponible:true}}),false);
 assert.doesNotMatch(tr.MSG_SIN_URGENCIAS,/dolor/i);assert.match(tr.MSG_SIN_URGENCIAS,/no atiende urgencias/);
});
test('modo pago total no bloquea reprogramar un turno ya pagado',()=>{
 const t=turnoP();const lim=new Date('2027-03-12T14:00:00-03:00').getTime();
 // La reagenda depende solo del turno (servidor), nunca del modo de reserva del perfil.
 assert.equal(tp.puedeReprogramarAhora(t,lim-1000),true);
 assert.equal(tr.puedeSacarTurnoNuevo({reserva_consulta:{modo:'PARTICULAR_PAGO_TOTAL',disponible:false}}),false);
});
const tc = await source('../src/lib/turnoConfiguracion.ts');
// CBU ficticio con verificadores correctos (mismo algoritmo que el servidor).
function cbuFicticio(p7,c13){
 const dv=(s,p)=>String((10-[...s].reduce((a,ch,i)=>a+Number(ch)*p[i],0)%10)%10);
 return p7+dv(p7,[7,1,3,9,7,1,3])+c13+dv(c13,[3,9,7,1,3,9,7,1,3,9,7,1,3]);
}
const CBU_A=cbuFicticio('0000003','1000000000001');
test('configurar consultas: solo médico con ficha, nunca paciente ni secretaría',()=>{
 assert.equal(tc.puedeConfigurarConsultas({rol:'medico',medico_id:7}),true);
 assert.equal(tc.puedeConfigurarConsultas({rol:'MEDICO',medico_id:7}),true);
 for(const p of [null,undefined,{rol:'medico',medico_id:null},{rol:'medico'},{rol:'paciente',medico_id:7},{rol:'secretaria',medico_id:7},{rol:'medico',medico_id:0}]){
  assert.equal(tc.puedeConfigurarConsultas(p),false);
 }
 assert.equal(tc.claveSesion({id:1,rol:'medico',medico_id:7}),'1:7');
 assert.notEqual(tc.claveSesion({id:1,rol:'medico',medico_id:7}),tc.claveSesion({id:2,rol:'medico',medico_id:8}));
 assert.equal(tc.claveSesion({id:3,rol:'paciente',medico_id:null}),'');
});
test('CBU: igual que el servidor, ASCII estricto, sin bloques en cero y sin excepciones',()=>{
 assert.equal(tc.cbuValido(CBU_A),true);
 assert.equal(tc.cbuValido(tc.limpiarCbu(`${CBU_A.slice(0,8)} - ${CBU_A.slice(8)}`)),true);
 const malo=CBU_A.slice(0,-1)+String((Number(CBU_A.at(-1))+1)%10);
 for(const x of [malo,CBU_A.slice(0,21),'0'.repeat(22),'٠'.repeat(22),'²'.repeat(22),'０'.repeat(22),'0'.repeat(8)+CBU_A.slice(8),CBU_A.slice(0,8)+'0'.repeat(14),null,undefined,123,'a'.repeat(22)]){
  assert.equal(tc.cbuValido(x),false,String(x));
 }
 assert.equal(tc.limpiarCbu('12/34'),'12/34'); // solo espacio, guion y punto
});
test('importe ARS y horas: formatos argentinos y sin tope arbitrario de anticipación',()=>{
 assert.equal(tc.parseImporte('20000'),'20000.00');
 assert.equal(tc.parseImporte('20.000'),'20000.00');
 assert.equal(tc.parseImporte('$ 20.000,5'),'20000.50');
 assert.equal(tc.parseImporte('1500.75'),'1500.75');
 assert.equal(tc.parseImporte(''),null);
 for(const x of ['0','-5','abc','1,2,3','20.00.0','12345678901']) assert.equal(tc.parseImporte(x),undefined,x);
 assert.equal(tc.importeParaCampo('20000.00'),'20000');
 assert.equal(tc.importeParaCampo('20000.50'),'20000,50');
 assert.equal(tc.importeLegible('1234567.00'),'$ 1.234.567');
 assert.equal(tc.parseHoras('0'),0);
 assert.equal(tc.parseHoras('2000'),2000); // > 720 h: lo define el médico
 for(const x of ['-1','1.5','','٣',' ','2147483648']) assert.equal(tc.parseHoras(x),undefined,x);
});
test('todo apagado por defecto y formulario desde el servidor',()=>{
 const v=tc.formVacio();
 assert.equal(v.habilitada,false);assert.equal(v.version,0);assert.deepEqual(v.reglas,[]);assert.deepEqual(v.secretarias,[]);
 assert.equal(v.anticipacion,'2'); // TURNOS-M06c: piso de 2 días hábiles
 const f=tc.formDesdeServidor({version:3,habilitada:true,todos_los_dias:false,dias_semana:[4,1,1,9],importe_particular:'20000.00',
  anticipacion_minima_dias_habiles:5,anticipacion_minima_horas:120,cbu:CBU_A,cbu_titular:'Titular Ficticio',
  reglas:[{id:5,obra_social_id:2,obra_social_nombre:'OS Ficticia',plan:'210',no_atiende:false,precio_especial:'12000.00'}],
  secretarias:[{usuario_id:9,nombre:'Sec Ficticia',puede_ver_totales:true,puede_hacer_cierres:false,vigente:false}]});
 assert.deepEqual(f.dias_semana,[1,4]);
 assert.equal(f.importe,'20000');assert.equal(f.anticipacion,'5');
 // Servidor anterior (solo horas): nunca se muestran 48 h como 48 días.
 assert.equal(tc.formDesdeServidor({anticipacion_minima_horas:48}).anticipacion,'2');
 assert.equal(f.reglas[0].precio,'12000');assert.equal(f.secretarias[0].vigente,false);
 assert.equal(tc.resumenDias(f),'Mar · Vie');
});
test('M06c plazo en días hábiles: entero, piso 2, sin fracciones ni desbordes',()=>{
 assert.equal(tc.LABEL_ANTICIPACION_DIAS,'Anticipación mínima en días hábiles');
 assert.equal(tc.MSG_ANTICIPACION_DIAS,'Como mínimo tienen que pasar dos días hábiles completos entre la reserva y el turno');
 assert.equal(tc.parseDiasHabiles('2'),2);assert.equal(tc.parseDiasHabiles(' 90 '),90);
 assert.equal(tc.parseDiasHabiles('3650'),3650);
 for(const x of ['0','1','-2','2.5','2,0','2.0','','٣','abc','3651','99999999999999999999',2,true,null,undefined])
  assert.equal(tc.parseDiasHabiles(x),undefined,String(x));
 const base={...tc.formVacio(),importe:'20000',cbu:CBU_A,cbu_titular:'Titular Ficticio'};
 for(const x of ['0','1','1.5','-3']) assert.equal(tc.validarFormulario({...base,anticipacion:x}).campos.anticipacion,tc.MSG_ANTICIPACION_DIAS_INVALIDA,x);
 assert.equal(tc.validarFormulario({...base,anticipacion:'5000'}).campos.anticipacion,tc.MSG_ANTICIPACION_DIAS_GRANDE);
 assert.equal(tc.validarFormulario({...base,anticipacion:'2'}).campos.anticipacion,undefined); // volver al mínimo
 assert.equal(tc.payloadDesdeForm({...base,anticipacion:'2'}).anticipacion_minima_dias_habiles,2);
 assert.ok(!('anticipacion_minima_horas' in tc.payloadDesdeForm(base)));
 const err=tc.mensajeDeError({status:400,fields:{anticipacion_minima_dias_habiles:tc.MSG_ANTICIPACION_DIAS_INVALIDA}});
 assert.equal(err.campos.anticipacion,tc.MSG_ANTICIPACION_DIAS_INVALIDA);
});
test('validaciones del formulario alineadas con el servidor',()=>{
 const ok={...tc.formVacio(),importe:'20000',cbu:CBU_A,cbu_titular:'Titular Ficticio'};
 assert.equal(tc.hayErrores(tc.validarFormulario(ok)),false);
 const e=tc.validarFormulario({...tc.formVacio(),habilitada:true,todos_los_dias:false,dias_semana:[],cbu:'0'.repeat(22),anticipacion:'1.5'});
 assert.ok(e.campos.importe&&e.campos.dias_semana&&e.campos.anticipacion);
 assert.equal(e.campos.cbu,tc.MSG_CBU);
 assert.ok(e.campos.cbu_titular);
 const reglas=[
  {clave:'a',obra_social_id:2,obra_social_nombre:'X',plan:'plan  210',no_atiende:false,precio:'30000'}, // > importe
  {clave:'b',obra_social_id:2,obra_social_nombre:'X',plan:'PLAN 210',no_atiende:true,precio:''},     // duplicada
  {clave:'c',obra_social_id:null,obra_social_nombre:'',plan:'',no_atiende:true,precio:''},
  {clave:'d',obra_social_id:3,obra_social_nombre:'Y',plan:'',no_atiende:false,precio:''},
 ];
 const er=tc.validarFormulario({...ok,reglas});
 assert.match(er.reglas.a,/no puede superar/);assert.match(er.reglas.b,/ya tienen/);
 assert.match(er.reglas.c,/Elegí/);assert.match(er.reglas.d,/precio especial o marcá/);
});
test('payload: no atiende viaja sin precio (tarifa particular), sin médico ni claves extra',()=>{
 const f={...tc.formVacio(),version:2,importe:'20.000',anticipacion:'90',cbu:`${CBU_A.slice(0,8)} ${CBU_A.slice(8)}`,cbu_titular:' Titular ',
  todos_los_dias:false,dias_semana:[3,0],
  reglas:[{clave:'a',obra_social_id:2,obra_social_nombre:'X',plan:' plan 410 ',no_atiende:true,precio:'5000'}],
  secretarias:[{usuario_id:9,nombre:'S',puede_ver_totales:false,puede_hacer_cierres:true,vigente:true}]};
 const p=tc.payloadDesdeForm(f);
 assert.deepEqual(Object.keys(p).sort(),['anticipacion_minima_dias_habiles','cbu','cbu_titular','dias_semana','habilitada','importe_particular','reglas','secretarias','todos_los_dias','version']);
 assert.equal(p.cbu,CBU_A);assert.equal(p.cbu_titular,'Titular');assert.equal(p.importe_particular,'20000.00');
 assert.equal(p.anticipacion_minima_dias_habiles,90);assert.deepEqual(p.dias_semana,[0,3]);
 assert.deepEqual(p.reglas,[{obra_social_id:2,plan:'PLAN 410',no_atiende:true,precio_especial:null}]);
 assert.deepEqual(p.secretarias,[{usuario_id:9,puede_ver_totales:false,puede_hacer_cierres:true}]);
 assert.match(tc.MSG_NO_ATIENDE,/particular/);assert.match(tc.MSG_NO_ATIENDE,/No se factura a la obra social/);
 assert.match(tc.MSG_TRANSFERENCIA,/transferencia/);
});
test('errores del servidor: 409 pide recargar y nunca muestra texto técnico',()=>{
 const c=tc.mensajeDeError(new ApiError('x',409));
 assert.equal(c.conflicto,true);assert.match(c.mensaje,/Recargá/);
 const v=tc.mensajeDeError(new ApiError('x',400,{cbu:tc.MSG_CBU,reglas:'Regla 1: Elegí una obra social activa del catálogo.'}));
 assert.equal(v.campos.cbu,tc.MSG_CBU);assert.match(v.mensaje,/Regla 1/);
 assert.match(tc.mensajeDeError(new ApiError('x',0)).mensaje,/conectar/);
 assert.match(tc.mensajeDeError(new ApiError('Traceback',500),'cargar').mensaje,/No se pudo cargar/);
 assert.doesNotMatch(tc.mensajeDeError(new ApiError('Traceback',500)).mensaje,/Traceback/);
 assert.doesNotMatch(tc.MSG_PILOTO_APAGADO,/MOBILE_|flag/i);
});
test('opciones: búsqueda de obras y secretarías no repetidas',()=>{
 const obras=[{id:1,nombre:'OSDE'},{id:2,nombre:'Swiss Medical'},{id:3,nombre:'OSPE'}];
 assert.deepEqual(tc.filtrarObras(obras,'os').map(o=>o.id),[1,3]);
 assert.deepEqual(tc.filtrarObras(obras,'  '),[]);
 assert.deepEqual(tc.secretariasDisponibles([{id:1,nombre:'A'},{id:2,nombre:'B'}],[{usuario_id:1}]).map(o=>o.id),[2]);
 assert.deepEqual(tc.alternarDia([3,1],0),[0,1,3]);assert.deepEqual(tc.alternarDia([0,1,3],1),[0,3]);
});
// ============================================================ TURNOS-M06 (pagos CBU)
const rc = await source('../src/lib/reservaCbu.ts');
const { createUploader, createImageDownloader, base64DesdeBytes, tipoImagenPorFirma, origenPermitido, rutaRelativa } = await source('../src/lib/client.ts');
const CBU_PAC = cbuFicticio('0000005','2000000000002');
const CBU_M06 = {modo:'PARTICULAR_PAGO_TOTAL',disponible:false,mensaje:'x',circuito:'TRANSFERENCIA_CBU'};
test('M06 decisión: circuito CBU aunque disponible=false; servidores M03 sin cambios',()=>{
 const d=tr.decisionReservaConsulta({reserva_consulta:CBU_M06});
 assert.equal(d.tipo,'cbu');assert.equal(tr.puedeReservarConCbu({reserva_consulta:CBU_M06}),true);
 // Nunca el POST directo de alta con el piloto activo.
 assert.equal(tr.puedeSacarTurnoNuevo({reserva_consulta:CBU_M06}),false);
 assert.equal(tr.puedeSacarTurnoNuevo({reserva_consulta:{...CBU_M06,disponible:true}}),false);
 // Servidor anterior / sin flag / circuito desconocido: comportamiento M03.
 for(const p of [null,{},{reserva_consulta:{modo:'SIN_COBRO',disponible:true}}]) assert.equal(tr.decisionReservaConsulta(p).tipo,'actual');
 assert.equal(tr.decisionReservaConsulta({reserva_consulta:{modo:'PARTICULAR_PAGO_TOTAL',disponible:false}}).tipo,'pago_no_disponible');
 assert.equal(tr.decisionReservaConsulta({reserva_consulta:{...CBU_M06,circuito:'OTRO'}}).tipo,'pago_no_disponible');
 assert.equal(tr.decisionReservaConsulta({reserva_consulta:{...CBU_M06,modo:'DESCONOCIDO'}}).tipo,'pago_no_disponible');
 assert.match(d.mensaje,/transferencia/);assert.doesNotMatch(d.mensaje,/MOBILE_|flag/i);
 // La reprogramación de un turno ya pagado no depende del modo.
 assert.equal(tp.puedeReprogramarAhora(turnoP(),new Date('2027-03-12T14:00:00-03:00').getTime()-1000),true);
});
test('M06 configuración: el aviso aclara que la config es privada y el CBU se comparte al retener',()=>{
 assert.doesNotMatch(tc.MSG_TRANSFERENCIA,/Solo vos ves/i);
 assert.match(tc.MSG_TRANSFERENCIA,/privada/);assert.match(tc.MSG_TRANSFERENCIA,/compartimos el CBU y el titular/);
 assert.match(tc.MSG_TRANSFERENCIA,/retiene/);
});
test('M06 monto ARS y fechas en horario argentino sin depender del huso del teléfono',()=>{
 assert.equal(rc.importeArs('10000.00'),'$ 10.000');assert.equal(rc.importeArs('1234567.5'),'$ 1.234.567,50');
 assert.equal(rc.importeArs('0.99'),'$ 0,99');
 for(const x of ['','abc','-5','1,5',null,undefined,'1e5']) assert.equal(rc.importeArs(x),'—');
 assert.equal(rc.horaArg('2027-03-12T12:00:00Z'),'09:00');
 assert.equal(rc.fechaHoraArg('2027-03-12T02:30:00Z'),'jueves 11 mar · 23:30 h');
 assert.equal(rc.fechaHoraArg('x'),'—');
 assert.equal(rc.hoyArgKey(Date.parse('2027-03-12T02:00:00Z')),'2027-03-11');
});
test('M06 reloj: contador según hora del servidor y nunca negativo',()=>{
 const tel=Date.parse('2027-03-12T10:00:00Z');
 const desf=rc.desfaseServidor('2027-03-12T10:05:00Z',tel); // servidor 5 min adelantado
 assert.equal(desf,5*60000);
 assert.equal(rc.restanteMs('2027-03-12T12:00:00Z',desf,tel),115*60000);
 assert.equal(rc.restanteMs('2027-03-12T10:00:00Z',desf,tel),0);
 assert.equal(rc.restanteMs(null,0,tel),0);assert.equal(rc.desfaseServidor('basura',tel),0);
 assert.equal(rc.formatoRestante(65*60000),'1 h 05 min');assert.equal(rc.formatoRestante(249000),'4 min 09 s');
 assert.equal(rc.formatoRestante(-5),'0 s');
});
test('M06c fechas desde la primera permitida por el servidor, sin días previos ni reloj del teléfono',()=>{
 // Solicitud jueves 17/12/2026 con 2 días hábiles: el servidor informa el martes 22.
 const m={id:1,especialidad_id:3,dias_semana:[0,1,2,3,4,5,6],anticipacion_minima_dias_habiles:2,fecha_minima_reserva:'2026-12-22'};
 const hoy='2026-12-17';
 assert.equal(rc.inicioBusquedaReserva(m,hoy),'2026-12-22');
 const fs=rc.fechasReserva(m,hoy,5);
 assert.deepEqual(fs,['2026-12-22','2026-12-23','2026-12-24','2026-12-25','2026-12-26']);
 for(const f of ['2026-12-18','2026-12-21']){assert.ok(!fs.includes(f));assert.equal(rc.fechaPermitida(m,f,hoy),false);}
 assert.equal(rc.fechaPermitida(m,'2026-12-22',hoy),true);
 // Plazo mayor a 60 días: la ventana se mantiene desde la fecha mínima.
 const lejos={...m,fecha_minima_reserva:'2027-04-01',dias_semana:[3]};
 assert.deepEqual(rc.fechasReserva(lejos,hoy,2),['2027-04-01','2027-04-08']);
 // Teléfono en otra zona (UTC+9): "hoy" sale del reloj del servidor en hora argentina.
 const tel=Date.parse('2026-12-17T20:00:00Z'); // 17:00 en Argentina, ya 18/12 en Tokio
 assert.equal(rc.hoyArgKey(tel+rc.desfaseServidor('2026-12-17T20:00:00-00:00',tel)),'2026-12-17');
 // Servidor anterior sin fecha mínima: comportamiento previo desde hoy.
 assert.equal(rc.inicioBusquedaReserva({dias_semana:[0]},hoy),hoy);
 assert.equal(rc.inicioBusquedaReserva({...m,fecha_minima_reserva:'basura'},hoy),hoy);
 // Texto del plazo para el paciente.
 assert.match(rc.textoPlazo(m),/al menos 2 días hábiles completos/);assert.match(rc.textoPlazo(m),/mar 22 dic/);
 assert.equal(rc.textoPlazo({anticipacion_minima_horas:24}),'Reservá con al menos 24 h de anticipación.');
});
test('M06c plazo desactualizado: se detecta, se aplica el del servidor y se invalida lo elegido',()=>{
 const m={id:1,dias_semana:[0,1,2,3,4],anticipacion_minima_dias_habiles:2,fecha_minima_reserva:'2026-12-22'};
 const resp={fecha:'2026-12-22',anticipacion_minima_dias_habiles:3,fecha_minima_reserva:'2026-12-23',slots:[]};
 const plazo=rc.plazoDeRespuesta(resp);
 assert.deepEqual(plazo,{dias:3,fechaMinima:'2026-12-23'});
 assert.equal(rc.plazoCambio(m,plazo),true);
 assert.equal(rc.plazoCambio(m,{dias:2,fechaMinima:'2026-12-22'}),false);
 const nuevo=rc.aplicarPlazo(m,plazo);
 assert.equal(nuevo.fecha_minima_reserva,'2026-12-23');assert.equal(m.fecha_minima_reserva,'2026-12-22');
 assert.equal(rc.fechaPermitida(nuevo,'2026-12-22','2026-12-18'),false);
 for(const malo of [null,{},{fecha_minima_reserva:'2026-12-23'},{anticipacion_minima_dias_habiles:1,fecha_minima_reserva:'2026-12-23'}])
  assert.equal(rc.plazoDeRespuesta(malo),null);
 const err=new Error('Este profesional pide reservar con al menos 2 días hábiles completos de anticipación.');
 err.status=400;err.fields={code:'anticipacion_minima',fecha_minima_reserva:'2026-12-23'};
 assert.equal(rc.esErrorPlazo(err),true);
 assert.equal(rc.esErrorPlazo({status:409,fields:{code:'recotizar'}}),false);assert.equal(rc.esErrorPlazo(null),false);
 assert.match(rc.mensajeSeguro(err).mensaje,/días hábiles/);
});
test('M06c error de plazo al cotizar: el indicador se apaga, queda reintento y una respuesta vieja no cierra la nueva',()=>{
 const vistos=[];const ctl=rc.crearControlPedidos('C1:7:paciente',o=>vistos.push(o),{carga:true});
 assert.deepEqual(ctl.ocupados(),{carga:true,slots:false,coti:false});
 const c1=ctl.iniciar('coti');assert.equal(ctl.ocupados().coti,true);
 // Respuesta anticipacion_minima: la pantalla invalida la selección ANTES del finally.
 ctl.nuevaSeleccion();
 assert.equal(ctl.ocupados().coti,false,'los horarios nuevos no quedan inhabilitados');
 assert.equal(ctl.vigente(c1),false);
 ctl.terminar(c1);assert.equal(ctl.ocupados().coti,false);
 // Nuevo día y nueva cotización; la respuesta tardía del pedido viejo no la cierra.
 const s2=ctl.iniciar('slots');ctl.terminar(s2);assert.equal(ctl.ocupados().slots,false);
 const c2=ctl.iniciar('coti');ctl.terminar(c1);
 assert.equal(ctl.ocupados().coti,true);assert.equal(ctl.vigente(c2),true);
 // Rechazo sin pedido nuevo (no es de plazo): se apaga y se puede reintentar.
 ctl.terminar(c2);assert.equal(ctl.ocupados().coti,false);
 const c3=ctl.iniciar('coti');assert.equal(ctl.vigente(c3),true);assert.equal(ctl.ocupados().coti,true);
 ctl.terminar(c3);assert.equal(ctl.ocupados().coti,false);
 // El aviso se emite con copias (el estado de la pantalla no comparte el objeto interno).
 assert.ok(vistos.length>0);vistos[0].coti='x';assert.equal(ctl.ocupados().coti,false);
 // El error trae el plazo vigente: se recuperan los días aunque la recarga falle.
 const m={id:1,dias_semana:[0,1,2,3,4],anticipacion_minima_dias_habiles:2,fecha_minima_reserva:'2026-12-22'};
 const err=new Error('Este profesional pide reservar con al menos 3 días hábiles completos de anticipación.');
 err.status=400;err.fields={code:'anticipacion_minima',anticipacion_minima_dias_habiles:3,fecha_minima_reserva:'2026-12-23'};
 const fresco=rc.medicoTrasErrorPlazo(m,err);
 assert.equal(fresco.fecha_minima_reserva,'2026-12-23');assert.equal(fresco.anticipacion_minima_dias_habiles,3);
 assert.equal(rc.fechaPermitida(fresco,'2026-12-22','2026-12-18'),false);assert.equal(m.fecha_minima_reserva,'2026-12-22');
 // Sin plazo completo en el error, u otro error: el médico no cambia (lo corrige la recarga).
 const incompleto=Object.assign(new Error('x'),{status:400,fields:{code:'anticipacion_minima'}});
 assert.equal(rc.medicoTrasErrorPlazo(m,incompleto),m);
 assert.equal(rc.medicoTrasErrorPlazo(m,{status:409,fields:{code:'recotizar'}}),m);
 assert.equal(rc.medicoTrasErrorPlazo(null,err),null);
});
test('M06c carreras: cambiar día, médico o volver descarta horarios y cotización en vuelo',()=>{
 const ctl=rc.crearControlPedidos('C1:7:paciente');
 // Día A: horarios y cotización en vuelo (red lenta).
 const sA=ctl.iniciar('slots');ctl.terminar(sA);const cA=ctl.iniciar('coti');
 // El paciente vuelve y elige el día B (o otro médico): nada de A puede abrir la confirmación.
 ctl.nuevaSeleccion();
 assert.equal(ctl.vigente(cA),false);assert.equal(ctl.vigente(sA),false);
 assert.deepEqual(ctl.ocupados(),{carga:false,slots:false,coti:false});
 const sB=ctl.iniciar('slots');
 assert.equal(ctl.vigente(sB),true);assert.equal(ctl.ocupados().slots,true);
 // Doble toque de día: el pedido anterior de horarios queda descartado, el último manda.
 const sB2=ctl.iniciar('slots');assert.equal(ctl.vigente(sB),false);
 ctl.terminar(sB);assert.equal(ctl.ocupados().slots,true);ctl.terminar(sB2);assert.equal(ctl.ocupados().slots,false);
 // Carga general en vuelo (foco, segundo plano o cambio de día): sigue valiendo para la
 // lista, pero no toca la selección nueva si el paciente cambió de día o médico.
 const k1=ctl.iniciar('carga');ctl.nuevaSeleccion();
 assert.equal(ctl.vigente(k1),true);assert.equal(ctl.mismaSeleccion(k1),false);
 // Una carga más nueva descarta la anterior; la vieja no apaga el indicador de la nueva.
 const k2=ctl.iniciar('carga');assert.equal(ctl.vigente(k1),false);
 ctl.terminar(k1);assert.equal(ctl.ocupados().carga,true);
 assert.equal(ctl.mismaSeleccion(k2),true);ctl.terminar(k2);assert.equal(ctl.ocupados().carga,false);
 // Retener sin pedido propio: la foto de la selección detecta un cambio en el medio.
 const foto=ctl.instantanea();assert.equal(ctl.mismaSeleccion(foto),true);
 ctl.nuevaSeleccion();assert.equal(ctl.mismaSeleccion(foto),false);
});
test('M06c cambio de clínica, usuario o rol: todo lo que estaba en vuelo se descarta',()=>{
 const ctl=rc.crearControlPedidos(rc.claveContexto('C1',{id:7,rol:'paciente'}));
 const k=ctl.iniciar('carga');const s=ctl.iniciar('slots');const c=ctl.iniciar('coti');const foto=ctl.instantanea();
 ctl.cambiarContexto(rc.claveContexto('C1',{id:7,rol:'paciente'})); // mismo contexto: no-op
 for(const t of [k,s,c]) assert.equal(ctl.vigente(t),true);
 ctl.cambiarContexto(rc.claveContexto('C2',{id:7,rol:'paciente'}));
 for(const t of [k,s,c]) assert.equal(ctl.vigente(t),false);
 assert.equal(ctl.mismaSeleccion(k),false);assert.equal(ctl.mismaSeleccion(foto),false);
 assert.notEqual(ctl.instantanea().contexto,foto.contexto);
 assert.deepEqual(ctl.ocupados(),{carga:false,slots:false,coti:false});
 // Las respuestas tardías del contexto anterior no prenden ni apagan nada del nuevo.
 const k2=ctl.iniciar('carga');ctl.terminar(k);assert.equal(ctl.ocupados().carga,true);
 ctl.terminar(k2);assert.equal(ctl.ocupados().carga,false);
});
test('M06 elegibilidad: solo días habilitados (0=lunes) y una reserva en trámite por especialidad',()=>{
 const m={id:1,especialidad_id:3,dias_semana:[0,3]}; // lunes y jueves
 assert.equal(rc.diaSemanaServidor('2027-03-15'),0);
 assert.equal(rc.fechaHabilitada(m,'2027-03-15'),true);assert.equal(rc.fechaHabilitada(m,'2027-03-16'),false);
 assert.equal(rc.fechaHabilitada(null,'2027-03-15'),false);assert.equal(rc.fechaHabilitada(m,'15/03/2027'),false);
 assert.deepEqual(rc.proximasFechasHabilitadas(m,'2027-03-14',3),['2027-03-15','2027-03-18','2027-03-22']);
 assert.deepEqual(rc.proximasFechasHabilitadas({dias_semana:[]},'2027-03-14'),[]);
 const ahora=Date.parse('2027-03-12T10:00:00Z');
 const res=[resP({id:1,medico:{id:1,nombre:'A',especialidad:'X'}}),resP({id:2,estado:'CONFIRMADA',medico:{id:2,nombre:'B',especialidad:'Y'}})];
 const occ=rc.especialidadesEnTramite(res,[{id:1,especialidad_id:3},{id:2,especialidad_id:4}],0,ahora);
 assert.deepEqual([...occ],[3]);
});
function resP(extra={}){
 return {id:7,estado:'PENDIENTE_COMPROBANTE',medico:{id:1,nombre:'Doc Ficticio',especialidad:'Clínica'},
  fecha_hora_inicio:'2027-03-20T12:00:00Z',fecha_hora_fin:'2027-03-20T12:20:00Z',importe:'10000.00',moneda:'ARS',
  vence_en:'2027-03-12T12:00:00Z',fecha_servidor:'2027-03-12T10:00:00Z',motivo:'',turno_id:null,
  puede_cargar_comprobante:true,comprobantes_cargados:0,condiciones_version:'v1',
  transferencia:{cbu:CBU_PAC,titular:'Titular Ficticio',importe:'10000.00',moneda:'ARS'},...extra};
}
test('M06 estados: CBU solo con retención vigente; vencida retira instrucciones y vuelve a agenda',()=>{
 const t0=Date.parse('2027-03-12T10:00:00Z');
 const p=rc.vistaReserva(resP(),0,t0);
 assert.equal(p.estado,'PENDIENTE_COMPROBANTE');assert.equal(p.mostrarTransferencia,true);
 assert.equal(p.puedeEnviarComprobante,true);assert.match(p.descripcion,/NO es un turno confirmado/);
 const v=rc.vistaReserva(resP(),0,Date.parse('2027-03-12T12:00:00Z'));
 assert.equal(v.estado,'VENCIDA');assert.equal(v.mostrarTransferencia,false);assert.equal(v.puedeEnviarComprobante,false);
 assert.equal(v.volverAgenda,true);
 // El reloj del servidor manda: teléfono atrasado 3 h no extiende el plazo.
 assert.equal(rc.vistaReserva(resP(),3*3600000,t0).estado,'VENCIDA');
 const rev=rc.vistaReserva(resP({estado:'EN_REVISION',transferencia:null,vence_en:null}),0,t0+9e9);
 assert.equal(rev.estado,'EN_REVISION');assert.equal(rev.puedeEnviarComprobante,false);assert.equal(rev.enTramite,true);
 assert.match(rev.descripcion,/No hagas otra transferencia/);assert.equal(rev.volverAgenda,false);
 const cor=rc.vistaReserva(resP({estado:'CORRECCION',transferencia:null,vence_en:null,motivo:'Falta fecha'}),0,t0+9e9);
 assert.equal(cor.puedeEnviarComprobante,true);assert.equal(cor.mostrarTransferencia,false);assert.match(cor.descripcion,/No transfieras de nuevo/);
 const des=rc.vistaReserva(resP({estado:'DESCARTADA',transferencia:null}),0,t0);
 assert.equal(des.volverAgenda,true);assert.equal(des.enTramite,false);
 assert.equal(rc.vistaReserva(resP({estado:'RARO'}),0,t0).estado,'DESCARTADA');
 assert.equal(rc.reservasEnTramite([resP(),resP({estado:'CONFIRMADA'})],0,t0).length,1);
});
test('M06 confirmado: enlace al turno vigente separado del recibo, nunca ids inválidos',()=>{
 const t0=Date.parse('2027-03-12T10:00:00Z');
 const c=rc.vistaReserva(resP({estado:'CONFIRMADA',transferencia:null,turno_id:10,turno_vigente_id:12}),0,t0);
 assert.equal(c.turnoVigenteId,12);assert.doesNotMatch(c.descripcion,/te avisamos|notific/i);
 assert.equal(rc.enlaceTurnoVigente({estado:'CONFIRMADA',turno_id:10,turno_vigente_id:null}),null); // cancelado
 assert.equal(rc.enlaceTurnoVigente({estado:'CONFIRMADA',turno_id:10}),10); // servidor M05
 for(const x of [0,-1,'12',1.5,'../x']) assert.equal(rc.enlaceTurnoVigente({estado:'CONFIRMADA',turno_id:10,turno_vigente_id:x}),null);
 assert.equal(rc.enlaceTurnoVigente({estado:'EN_REVISION',turno_id:10,turno_vigente_id:10}),null);
 assert.doesNotMatch(rc.MSG_PUSH_NO_GARANTIZADO,/te avisamos/i);
});
test('M06 condiciones: aceptación apagada por defecto y ligada a la cotización',()=>{
 const cond={version:'v1',hash:'h1',titulo:'T',clausulas:[],aviso_piloto:'',aviso_obra_social:'',requiere_aceptacion:true};
 const cot={cotizacion:'tok-1',vence_en:'2027-03-12T10:15:00Z',condiciones:cond};
 const t0=Date.parse('2027-03-12T10:00:00Z');
 assert.equal(rc.consentimientoVigente(null,cot),false);
 assert.equal(rc.puedeRetener({cotizacion:cot,consentimiento:null,desfaseMs:0,ahoraMs:t0,enviando:false}),false);
 const ok={cotizacion:'tok-1',version:'v1',hash:'h1'};
 assert.equal(rc.puedeRetener({cotizacion:cot,consentimiento:ok,desfaseMs:0,ahoraMs:t0,enviando:false}),true);
 assert.equal(rc.puedeRetener({cotizacion:cot,consentimiento:ok,desfaseMs:0,ahoraMs:t0,enviando:true}),false); // doble envío
 // Recotizar o condiciones nuevas invalidan la aceptación previa.
 assert.equal(rc.consentimientoVigente(ok,{...cot,cotizacion:'tok-2'}),false);
 assert.equal(rc.consentimientoVigente(ok,{...cot,condiciones:{...cond,hash:'h2'}}),false);
 assert.equal(rc.cotizacionVencida(cot,0,Date.parse('2027-03-12T10:15:00Z')),true);
 assert.equal(rc.puedeRetener({cotizacion:cot,consentimiento:ok,desfaseMs:16*60000,ahoraMs:t0,enviando:false}),false);
});
test('M06 avisos: precio especial, cobertura no atendida permite particular y sin facturar a la OS',()=>{
 const a=rc.avisosPrecio({origen_precio:'REGLA_PLAN',cobertura_no_atendida:false,aviso_obra_social:''});
 assert.ok(a.includes(rc.MSG_PRECIO_ESPECIAL));assert.ok(a.some(t=>/no se factura a tu obra social/.test(t)));
 const b=rc.avisosPrecio({origen_precio:'PARTICULAR',cobertura_no_atendida:true,aviso_obra_social:'Aviso del servidor.'});
 assert.ok(!b.includes(rc.MSG_PRECIO_ESPECIAL));assert.ok(b.includes(rc.MSG_COBERTURA_NO_ATENDIDA));assert.ok(b.includes('Aviso del servidor.'));
 assert.match(rc.MSG_COBERTURA_NO_ATENDIDA,/particular/);assert.match(rc.MSG_SOLO_TRANSFERENCIA,/transferencia al CBU/);
});
test('M06 selector de archivos: cancelación sin error, solo JPG/PNG ≤ 8 MB, sin PDF ni rutas externas',()=>{
 for(const r of [null,undefined,{canceled:true},{canceled:true,result:null},{canceled:false,result:null},{canceled:false,result:[]}]){
  assert.deepEqual(rc.interpretarSelector(r),{tipo:'cancelado'});
 }
 const ok=rc.interpretarSelector({canceled:false,result:{uri:'file:///cache/x1.png',type:'image/png',size:1000}});
 assert.equal(ok.tipo,'archivo');assert.equal(ok.archivo.tipo,'image/png');
 assert.equal(rc.interpretarSelector({canceled:false,result:[{uri:'content://p/1',mimeType:'image/jpg',size:5}]}).archivo.tipo,'image/jpeg');
 assert.equal(rc.interpretarSelector({canceled:false,result:{uri:'file:///c/foto.JPEG'}}).archivo.tipo,'image/jpeg');
 for(const f of [{uri:'file:///c/a.pdf',type:'application/pdf'},{uri:'file:///c/a.gif',type:'image/gif'},{uri:'https://evil.test/a.png',type:'image/png'},{uri:'file:///c/a.png',type:'image/png',size:0}]){
  const r=rc.interpretarSelector({canceled:false,result:f});
  assert.equal(r.tipo,'invalido');assert.equal(r.mensaje,rc.MSG_ARCHIVO_TIPO);
 }
 assert.equal(rc.interpretarSelector({canceled:false,result:{uri:'file:///c/a.png',type:'image/png',size:8*1024*1024+1}}).mensaje,rc.MSG_ARCHIVO_GRANDE);
 assert.equal(rc.validarDimensiones(199,800),rc.MSG_ARCHIVO_CHICO);assert.equal(rc.validarDimensiones(200,200),null);
 assert.equal(rc.validarDimensiones(0,0),rc.MSG_ARCHIVO_TIPO);
 assert.equal(rc.nombreGenerico('image/png'),'comprobante.png');assert.equal(rc.nombreGenerico('image/jpeg'),'comprobante.jpg');
 assert.match(rc.MSG_ARCHIVO_TIPO,/no se aceptan PDF/);
});
test('M06 verificación: motivo, referencia como el servidor, confirmación con tres controles',()=>{
 assert.equal(rc.motivoValido('  ab  c '),false);assert.equal(rc.motivoValido('Falta la fecha'),true);
 assert.equal(rc.motivoValido('x'.repeat(501)),false);
 assert.equal(rc.normalizarReferencia('op 123-456'),'OP123-456');
 for(const x of ['ab','----1','ñandu1234','x'.repeat(41),'12/34','']) assert.equal(rc.normalizarReferencia(x),null,x);
 assert.equal(rc.puedeConfirmar({acreditada:true,referencia:'OP-1234',confirmoExplicito:true}),true);
 assert.equal(rc.puedeConfirmar({acreditada:false,referencia:'OP-1234',confirmoExplicito:true}),false);
 assert.equal(rc.puedeConfirmar({acreditada:true,referencia:'OP-1234',confirmoExplicito:false}),false);
 assert.equal(rc.puedeConfirmar({acreditada:true,referencia:'x',confirmoExplicito:true}),false);
 assert.deepEqual(rc.accionesPermitidas({estado:'EN_REVISION',comprobantes:1}),['confirmar','corregir','descartar']);
 assert.deepEqual(rc.accionesPermitidas({estado:'CORRECCION',comprobantes:1}),['descartar']);
 for(const e of ['CONFIRMADA','DESCARTADA','PENDIENTE_COMPROBANTE','VENCIDA']) assert.deepEqual(rc.accionesPermitidas({estado:e,comprobantes:2}),[]);
 assert.deepEqual(rc.accionesPermitidas({estado:'EN_REVISION',comprobantes:0}),[]);
 assert.equal(rc.etiquetaMedico({medico_nombre:'Doc Ficticio',medico_id:3},true),'Doc Ficticio');
 assert.equal(rc.etiquetaMedico({medico_id:3},false),'');assert.equal(rc.etiquetaMedico({medico_id:3},true),'Profesional #3');
});
test('M06 errores seguros: sin texto técnico ni CBU; 409/404 piden actualizar; cambio de sesión',()=>{
 assert.match(rc.mensajeSeguro(new ApiError('x',0)).mensaje,/conectar/);
 assert.equal(rc.mensajeSeguro(new ApiError('x',401)).sesion,true);
 assert.equal(rc.mensajeSeguro(new ApiError('x',404)).noEncontrada,true);
 const c=rc.mensajeSeguro(new ApiError('La reserva ya está confirmada.',409));
 assert.equal(c.conflicto,true);assert.equal(c.mensaje,'La reserva ya está confirmada.');
 assert.doesNotMatch(rc.mensajeSeguro(new ApiError('Traceback (most recent call last)',400)).mensaje,/Traceback/);
 assert.doesNotMatch(rc.mensajeSeguro(new ApiError(`CBU ${CBU_PAC} inválido`,400)).mensaje,new RegExp(CBU_PAC));
 assert.match(rc.mensajeSeguro(new ApiError('Error interno',500),'subir').mensaje,/comprobante/);
 assert.equal(rc.mensajeSeguro(new Error(rc.MSG_SESION_CAMBIO)).sesion,true);
 assert.equal(rc.mensajeSeguro(new Error('La institución cambió. Volvé a consultar.')).sesion,true);
 assert.equal(rc.claveContexto('cehta',{id:1,rol:'paciente'}),'cehta:1:paciente');
 assert.notEqual(rc.claveContexto('cehta',{id:1,rol:'paciente'}),rc.claveContexto('icpl',{id:1,rol:'paciente'}));
 assert.notEqual(rc.claveContexto('cehta',{id:1,rol:'paciente'}),rc.claveContexto('cehta',{id:2,rol:'paciente'}));
 assert.equal(rc.claveContexto(null,{id:1,rol:'paciente'}),'');assert.equal(rc.claveContexto('cehta',null),'');
});
test('M06 subida: HTTPS al origen configurado, multipart sin JSON, timeout y sin filtrar datos',async()=>{
 assert.equal(origenPermitido('https://x.test'),true);assert.equal(origenPermitido('http://x.test'),false);
 assert.equal(origenPermitido('http://192.168.0.5:8000/',true),true);assert.equal(origenPermitido('http://192.168.0.5:8000/',false),false);
 for(const p of ['//evil.test/x','https://evil.test/x','x/y','/a b','/a\\b']) assert.equal(rutaRelativa(p),false,p);
 let llamado=null;
 const up=createUploader('https://example.test/api/movil',()=> 'tok',()=>{},()=>true,async(url,opt)=>{
  llamado={url,opt};return new Response(JSON.stringify({id:7,estado:'EN_REVISION'}),{status:201});
 });
 const form=new FormData();form.append('archivo','x');
 assert.deepEqual(await up('/reservas-cbu/7/comprobante/',form),{id:7,estado:'EN_REVISION'});
 assert.equal(llamado.url,'https://example.test/api/movil/reservas-cbu/7/comprobante/');
 assert.equal(llamado.opt.redirect,'error');assert.equal(llamado.opt.headers.Authorization,'Bearer tok');
 assert.equal(llamado.opt.headers['Content-Type'],undefined);assert.ok(llamado.opt.signal);
 await assert.rejects(up('//evil.test/x',form),ApiError);
 await assert.rejects(createUploader('http://example.test',()=>null,()=>{},()=>true,async()=>{throw new Error('no');})('/x/',form),/conexión segura/);
 const caido=createUploader('https://example.test',()=>null,()=>{},()=>true,async()=>{throw new Error(`secreto ${CBU_PAC}`);});
 const err=await caido('/x/',form).catch(e=>e);
 assert.match(err.message,/Verificá tu conexión/);assert.doesNotMatch(err.message,new RegExp(CBU_PAC));
 const timeout=createUploader('https://example.test',()=>null,()=>{},()=>true,(url,opt)=>new Promise((_,rej)=>opt.signal.addEventListener('abort',()=>rej(new Error('abort')))));
 await assert.rejects(timeout('/x/',form,{timeoutMs:5}),/Verificá tu conexión/);
});
test('M06 sesión: una respuesta vieja nunca cierra otra sesión ni aplica datos',async()=>{
 let cerradas=0;let vigente=true;
 const up=createUploader('https://example.test',()=> 'viejo',()=>{cerradas++;},()=>vigente,async()=>{
  vigente=false;return new Response('{}',{status:401});
 });
 const err=await up('/x/',new FormData()).catch(e=>e);
 assert.equal(cerradas,0);assert.match(err.message,/La sesión cambió/);
 vigente=true;
 const up2=createUploader('https://example.test',()=> 'tok',()=>{cerradas++;},()=>vigente,async()=>new Response('{}',{status:401}));
 await assert.rejects(up2('/x/',new FormData()),ApiError);assert.equal(cerradas,1);
 // Respuesta OK que llega después del cambio de sesión: se descarta.
 let v3=true;
 const up3=createUploader('https://example.test',()=> 'tok',()=>{},()=>v3,async()=>{v3=false;return new Response('{"id":1}',{status:201});});
 await assert.rejects(up3('/x/',new FormData()),/La sesión cambió/);
});
test('M06 descarga del comprobante: firma real, tope de tamaño, HTTPS y en memoria',async()=>{
 const png=new Uint8Array([0x89,0x50,0x4e,0x47,0x0d,0x0a,0x1a,0x0a,1,2,3]);
 const jpg=new Uint8Array([0xff,0xd8,0xff,0xe0,0,1]);
 assert.equal(tipoImagenPorFirma(png),'image/png');assert.equal(tipoImagenPorFirma(jpg),'image/jpeg');
 assert.equal(tipoImagenPorFirma(new TextEncoder().encode('%PDF-1.4')),null);
 assert.equal(base64DesdeBytes(new TextEncoder().encode('Man')),'TWFu');
 assert.equal(base64DesdeBytes(new TextEncoder().encode('Ma')),'TWE=');
 assert.equal(base64DesdeBytes(new Uint8Array([0xff])),Buffer.from([0xff]).toString('base64'));
 let opt=null;
 const dl=createImageDownloader('https://example.test/api/movil',()=> 'tok',()=>{},()=>true,async(url,o)=>{
  opt={url,o};return new Response(png,{status:200,headers:{'Content-Type':'image/png'}});
 });
 const r=await dl('/reservas-cbu/7/comprobante/?version=2');
 assert.equal(r.tipo,'image/png');assert.ok(r.dataUri.startsWith('data:image/png;base64,'));
 assert.equal(opt.o.redirect,'error');assert.equal(opt.o.headers.Authorization,'Bearer tok');assert.doesNotMatch(opt.url,/tok/);
 const html=createImageDownloader('https://example.test',()=>null,()=>{},()=>true,async()=>new Response('<html>',{status:200,headers:{'Content-Type':'image/png'}}));
 await assert.rejects(html('/x/'),/No se pudo mostrar el comprobante/);
 const grande=createImageDownloader('https://example.test',()=>null,()=>{},()=>true,async()=>new Response(png,{status:200}));
 await assert.rejects(grande('/x/',{maxBytes:4}),/No se pudo mostrar el comprobante/);
 const noEnc=createImageDownloader('https://example.test',()=>null,()=>{},()=>true,async()=>new Response(JSON.stringify({detail:'No encontramos esa reserva.'}),{status:404}));
 const e=await noEnc('/x/').catch(x=>x);assert.equal(e.status,404);assert.match(e.message,/No encontramos/);
 await assert.rejects(createImageDownloader('http://example.test',()=>null,()=>{},()=>true)('/x/'),/conexión segura/);
});
// ============================================================ TURNOS-M06b
const clientM06b = await source('../src/lib/client.ts');
test('M06b contrato Accept: JSON + imágenes (DRF negocia antes del GET), validando bytes',async()=>{
 // Mismo literal que prueba la API Django en movil/tests/test_turnos_m06b.py.
 assert.equal(clientM06b.ACCEPT_DESCARGA_IMAGEN,'application/json, image/png, image/jpeg');
 const png=new Uint8Array([0x89,0x50,0x4e,0x47,0x0d,0x0a,0x1a,0x0a,7,7]);
 let enviado=null;
 const dl=createImageDownloader('https://example.test/api/movil',()=> 'tok',()=>{},()=>true,async(url,o)=>{
  enviado=o.headers;return new Response(png,{status:200,headers:{'Content-Type':'image/png'}});
 });
 assert.equal((await dl('/reservas-cbu/7/comprobante/?version=2')).tipo,'image/png');
 assert.equal(enviado.Accept,clientM06b.ACCEPT_DESCARGA_IMAGEN);assert.equal(enviado.Authorization,'Bearer tok');
 // Aceptar JSON no relaja la validación: un JSON 200 (o HTML) nunca se muestra como imagen.
 const json200=createImageDownloader('https://example.test',()=>null,()=>{},()=>true,async()=>new Response('{"detail":"x"}',{status:200,headers:{'Content-Type':'application/json'}}));
 await assert.rejects(json200('/x/'),/No se pudo mostrar el comprobante/);
 // Rechazo del servidor en JSON: error seguro con el status, sin texto técnico.
 const prohibido=createImageDownloader('https://example.test',()=>null,()=>{},()=>true,async()=>new Response(JSON.stringify({detail:'Esta opción es para el profesional o la secretaría asignada.'}),{status:403,headers:{'Content-Type':'application/json'}}));
 const e=await prohibido('/x/').catch(x=>x);assert.equal(e.status,403);assert.doesNotMatch(e.message,/Traceback|406/);
 assert.equal(rc.mensajeSeguro(e,'ver').sinAcceso,true);
});
function filaV(extra={}){
 return {id:7,estado:'EN_REVISION',medico_id:1,paciente:'Apellido, Nombre',fecha_hora_inicio:'2027-03-20T12:00:00Z',importe:'10000.00',
  moneda:'ARS',sede:'CEHTA',comprobantes:1,ultima_version:1,motivo:'',turno_id:null,fecha_servidor:'2027-03-12T10:00:00Z',...extra};
}
test('M06b revisión: v1 vista se invalida si entra v2, cambia el estado, desaparece o se revoca',()=>{
 const rev=rc.revisionDe(filaV());
 assert.deepEqual(rev,{id:7,estado:'EN_REVISION',version:1});
 assert.equal(rc.revisionVigente(rev,[filaV()]),true);
 // v1 → corregir → v2: la bandeja trae la versión 2 → lo revisado ya no vale.
 assert.equal(rc.revisionVigente(rev,[filaV({ultima_version:2,comprobantes:2})]),false);
 assert.equal(rc.revisionVigente(rev,[filaV({estado:'CORRECCION'})]),false);
 assert.equal(rc.revisionVigente(rev,[filaV({id:8})]),false); // desapareció
 assert.equal(rc.revisionVigente(rev,[]),false); // acceso revocado / cola vacía
 assert.equal(rc.revisionVigente(null,[filaV()]),false);
 for(const v of [null,0,-1,1.5,'2',40000]) assert.equal(rc.revisionDe(filaV({ultima_version:v})),null,String(v));
 assert.equal(rc.revisionDe(filaV({comprobantes:0})),null);
 assert.equal(rc.mismaRevision(rev,{...rev}),true);assert.equal(rc.mismaRevision(rev,{...rev,version:2}),false);
 assert.match(rc.MSG_REVISION_CAMBIO,/último comprobante/);assert.doesNotMatch(rc.MSG_REVISION_CAMBIO,/\d{6}/);
});
test('M06b acciones: versión explícita de la fila revisada, nunca sin versión',()=>{
 const v2=rc.revisionDe(filaV({ultima_version:2,comprobantes:2}));
 assert.deepEqual(rc.cuerpoAccion('confirmar',v2,{motivo:'',referencia:'op 123-456'}),{referencia:'OP123-456',version_comprobante:2});
 assert.deepEqual(rc.cuerpoAccion('corregir',v2,{motivo:'  Falta la fecha ',referencia:''}),{motivo:'Falta la fecha',version_comprobante:2});
 assert.deepEqual(rc.cuerpoAccion('descartar',v2,{motivo:'Transferencia inexistente',referencia:''}),{motivo:'Transferencia inexistente',version_comprobante:2});
 // Sin revisión válida (o datos inválidos) no hay cuerpo: la app no envía nada.
 assert.equal(rc.cuerpoAccion('confirmar',null,{motivo:'',referencia:'OP-1234'}),null);
 assert.equal(rc.cuerpoAccion('confirmar',{id:7,estado:'EN_REVISION',version:0},{motivo:'',referencia:'OP-1234'}),null);
 assert.equal(rc.cuerpoAccion('corregir',v2,{motivo:'ab',referencia:''}),null);
 assert.equal(rc.cuerpoAccion('confirmar',v2,{motivo:'',referencia:'x'}),null);
 // 409 por versión obsoleta: mensaje del servidor seguro y marcado como conflicto (cerrar y refrescar).
 const m=rc.mensajeSeguro(new ApiError('El comprobante cambió desde que lo revisaste. Actualizamos la bandeja: revisá el último comprobante antes de decidir.',409));
 assert.equal(m.conflicto,true);assert.match(m.mensaje,/revisá el último comprobante/);
});
test('M06b envío incierto: sin respuesta o 5xx oculta instrucciones y reconcilia sin segundo pago',()=>{
 assert.equal(rc.envioIncierto(new ApiError('Verificá tu conexión',0)),true); // red / timeout
 assert.equal(rc.envioIncierto(new ApiError('x',502)),true);
 assert.equal(rc.envioIncierto(new ApiError('x',400)),false);assert.equal(rc.envioIncierto(new ApiError('x',409)),false);
 assert.equal(rc.envioIncierto(new ApiError(rc.MSG_SESION_CAMBIO,0)),false); // cambio de sesión: se descarta
 assert.equal(rc.envioIncierto(new Error('La institución cambió. Volvé a consultar.')),false);
 const pend={estado:'PENDIENTE_COMPROBANTE',comprobantes_cargados:0,puede_cargar_comprobante:true};
 assert.equal(rc.reconciliarEnvio({...pend,estado:'EN_REVISION',comprobantes_cargados:1,puede_cargar_comprobante:false},0),'recibido');
 assert.equal(rc.reconciliarEnvio({...pend,estado:'CORRECCION',comprobantes_cargados:2},1),'recibido');
 assert.equal(rc.reconciliarEnvio(pend,0),'pendiente');
 assert.equal(rc.reconciliarEnvio({...pend,estado:'CORRECCION',comprobantes_cargados:1},1),'pendiente');
 assert.equal(rc.reconciliarEnvio({...pend,estado:'VENCIDA',puede_cargar_comprobante:false},0),'terminal');
 assert.equal(rc.reconciliarEnvio(null,0),'terminal'); // revocada / desaparecida
 // Nunca instrucciones de pago (CBU) mientras el resultado es incierto.
 assert.equal(rc.mostrarInstruccionesPago({mostrarTransferencia:true},true),false);
 assert.equal(rc.mostrarInstruccionesPago({mostrarTransferencia:true},false),true);
 assert.equal(rc.mostrarInstruccionesPago(null,false),false);
 for(const t of [rc.MSG_ENVIO_INCIERTO,rc.MSG_ENVIO_NO_LLEGO]){
  assert.match(t,/(NO transfieras de nuevo|No hace falta transferir otra vez)/);assert.doesNotMatch(t,/\d{22}|error|http/i);
 }
});
test('REALIZADO: el médico ve «Atendido» y el paciente «Realizado»',()=>{
 const t=turnoP({estado:'REALIZADO',estado_presentacion:'REALIZADO'});
 assert.equal(estadoTurno(t,'medico').label,'Atendido');
 assert.equal(estadoTurno(t,'paciente').label,'Realizado');
 assert.equal(estadoTurno(t).label,'Realizado');
 assert.equal(estadoTurno(turnoP({estado_presentacion:'EN_ATENCION'}),'medico').label,'En atención');
});

// ---------------------------------------------------------------------------
// TURNOS-M07c: avisos de asistencia, coordinación y destinos de notificaciones.
// ---------------------------------------------------------------------------
const av = await source('../src/lib/avisoAsistencia.ts');
const ad = await source('../src/lib/avisoDestino.ts');
const T=(iso)=>new Date(iso).getTime();
// Turno presencial martes 16/03/2027 10:00 (BA); apertura lunes 12:00; cierre = inicio.
const avisoP=(extra={})=>({tipo:'PRESENCIAL',apertura:'2027-03-15T12:00:00-03:00',cierre:'2027-03-16T10:00:00-03:00',
 hora_referencia:'2027-03-15T12:00:00-03:00',elegible:true,acciones:['ASISTIRE','NO_ASISTIRE'],respondido:false,reagendar_hasta:null,...extra});
const turnoPres=(extra={},aviso={})=>({id:41,estado:'RESERVADO',tipo:'CONSULTA',asistencia_confirmada_en:null,
 requiere_aceptacion_paciente:false,fecha_hora_inicio:'2027-03-16T10:00:00-03:00',medico_nombre:'Dra. Prueba',
 aviso_asistencia:avisoP(aviso),...extra});
// Consulta pagada por app jueves 18/03/2027 09:00; víspera miércoles; reagenda hasta martes 14:00:00 (hábil anterior).
const avisoA=(extra={})=>({tipo:'PAGADO_APP',apertura:'2027-03-17T12:00:00-03:00',cierre:'2027-03-18T00:00:00-03:00',
 hora_referencia:'2027-03-17T12:00:00-03:00',elegible:true,acciones:['REAGENDAR'],respondido:false,
 reagendar_hasta:'2027-03-17T14:00:00-03:00',...extra});
const turnoPag=(extra={},aviso={})=>({id:52,estado:'CONFIRMADO',tipo:'CONSULTA',asistencia_confirmada_en:null,
 requiere_aceptacion_paciente:false,fecha_hora_inicio:'2027-03-18T09:00:00-03:00',puede_reprogramar:true,
 reprogramar_hasta:'2027-03-17T14:00:00-03:00',aviso_asistencia:avisoA(aviso),...extra});

test('M07c presencial: apertura 12:00 y cierre al inicio según la hora del servidor',()=>{
 const t=turnoPres();
 assert.deepEqual(av.respuestasDisponibles(t,T('2027-03-15T11:59:59-03:00')),[]);
 assert.deepEqual(av.respuestasDisponibles(t,T('2027-03-15T12:00:00-03:00')),['ASISTIRE','NO_ASISTIRE']);
 assert.deepEqual(av.respuestasDisponibles(t,T('2027-03-16T09:59:59-03:00')),['ASISTIRE','NO_ASISTIRE']);
 assert.deepEqual(av.respuestasDisponibles(t,T('2027-03-16T10:00:00-03:00')),[]);
 // El servidor decide: sin elegibilidad o sin acciones no se ofrece nada.
 assert.deepEqual(av.respuestasDisponibles(turnoPres({},{elegible:false,acciones:[]}),T('2027-03-15T13:00:00-03:00')),[]);
 assert.deepEqual(av.respuestasDisponibles(turnoPres({},{respondido:true}),T('2027-03-15T13:00:00-03:00')),[]);
 // Propuesta de secretaría pendiente o consulta en curso: rige aceptar/rechazar o nada.
 assert.deepEqual(av.respuestasDisponibles(turnoPres({requiere_aceptacion_paciente:true}),T('2027-03-15T13:00:00-03:00')),[]);
 assert.deepEqual(av.respuestasDisponibles(turnoPres({estado_presentacion:'EN_ATENCION'}),T('2027-03-15T13:00:00-03:00')),[]);
 assert.equal(av.recordatorioPagado(t,T('2027-03-15T13:00:00-03:00')),false);
});

test('M07c desfase: reloj y huso del celular distintos no cambian la ventana',()=>{
 // Celular adelantado 3 h (otro huso o reloj mal): recibido a las 15:00 "del teléfono".
 const recibido=T('2027-03-15T11:00:00-03:00')+3*3600*1000;
 const t=turnoPres({},{hora_referencia:'2027-03-15T11:00:00-03:00'});
 const desfase=av.desfaseAvisos([{id:1},t],recibido);
 assert.equal(desfase,-3*3600*1000);
 assert.deepEqual(av.respuestasDisponibles(t,recibido+desfase),[]); // 11:00 del servidor: todavía cerrado
 const inst=av.instantesRefresco([t],desfase);
 assert.ok(inst.includes(T('2027-03-15T12:00:00-03:00')-desfase)); // apertura en hora del teléfono
 assert.ok(inst.includes(T('2027-03-16T10:00:00-03:00')-desfase)); // cierre
 assert.equal(av.desfaseAvisos([{id:1,aviso_asistencia:null}],recibido),0); // legacy: reloj del teléfono
 assert.equal(av.horaBA('2027-03-16T13:00:00Z'),'10:00');
 assert.equal(av.fechaBA(T('2027-03-16T02:00:00Z')),'2027-03-15');
});

test('M07c pagado por app: solo recordatorio de víspera, nunca «mañana» el día del turno ni respuestas',()=>{
 const t=turnoPag();
 assert.equal(av.recordatorioPagado(t,T('2027-03-17T11:59:59-03:00')),false);
 assert.equal(av.recordatorioPagado(t,T('2027-03-17T12:00:00-03:00')),true);
 assert.equal(av.recordatorioPagado(t,T('2027-03-17T23:59:59-03:00')),true);
 assert.equal(av.recordatorioPagado(t,T('2027-03-18T00:00:00-03:00')),false);
 // Aunque el servidor (o un cierre raro) lo dejara abierto, el día del turno nunca es «mañana».
 assert.equal(av.recordatorioPagado(turnoPag({},{cierre:'2027-03-18T09:00:00-03:00'}),T('2027-03-18T07:00:00-03:00')),false);
 assert.deepEqual(av.respuestasDisponibles(t,T('2027-03-17T13:00:00-03:00')),[]);
 assert.match(av.tituloAviso(t,T('2027-03-17T13:00:00-03:00')),/^Mañana tenés tu consulta/);
 assert.match(av.tituloAviso(turnoPres(),T('2027-03-16T08:00:00-03:00')),/^Hoy tenés un turno/);
 const tarjeta=av.accionTarjetaAviso(t,T('2027-03-17T13:00:00-03:00'));
 assert.doesNotMatch(tarjeta.texto+tarjeta.boton,/Confirmar|cancel/i);
});

test('M07c reagenda desde el aviso hasta las 14:00:00 inclusive y solo si el servidor lo permite',()=>{
 const t=turnoPag();
 assert.equal(av.puedeReagendarDesdeAviso(t,T('2027-03-17T14:00:00-03:00')),true);
 assert.equal(av.puedeReagendarDesdeAviso(t,T('2027-03-17T14:00:00-03:00')+999),true);
 assert.equal(av.puedeReagendarDesdeAviso(t,T('2027-03-17T14:00:01-03:00')),false);
 assert.equal(av.puedeReagendarDesdeAviso(turnoPag({},{acciones:[]}),T('2027-03-17T13:00:00-03:00')),false);
 assert.equal(av.puedeReagendarDesdeAviso(turnoPag({puede_reprogramar:false}),T('2027-03-17T13:00:00-03:00')),false);
 assert.equal(av.puedeReagendarDesdeAviso(turnoPag({requiere_aceptacion_paciente:true}),T('2027-03-17T13:00:00-03:00')),false);
 // La tarjeta normal reprograma incluso ANTES del aviso (M01–M03, sin depender de la víspera).
 assert.equal(tp.puedeReprogramarAhora(t,T('2027-03-10T10:00:00-03:00')),true);
 assert.equal(av.puedeReagendarDesdeAviso(t,T('2027-03-10T10:00:00-03:00')),false);
 const inst=av.instantesRefresco([t],0);
 assert.ok(inst.includes(T('2027-03-17T14:00:01-03:00'))); // primer segundo fuera del plazo
});

test('M07c respuesta: un POST con la hora original y liberar solo con confirmación explícita',()=>{
 const t=turnoPres();
 assert.deepEqual(av.cuerpoRespuesta(t,'ASISTIRE',false),{respuesta:'ASISTIRE',inicio:'2027-03-16T10:00:00-03:00',confirmar_liberacion:false});
 assert.throws(()=>av.cuerpoRespuesta(t,'NO_ASISTIRE',false),/Confirmá/);
 assert.deepEqual(av.cuerpoRespuesta(t,'NO_ASISTIRE',true),{respuesta:'NO_ASISTIRE',inicio:'2027-03-16T10:00:00-03:00',confirmar_liberacion:true});
 const estudio=turnoPres({tipo:'ESTUDIO'});
 assert.match(av.textoConfirmarLiberacion(estudio),/indicación del estudio se conserva/);
 assert.doesNotMatch(av.textoConfirmarLiberacion(t),/indicación/);
 assert.match(av.textoRespuestaOk(estudio,'NO_ASISTIRE').texto,/indicación del estudio sigue vigente/);
 assert.match(av.textoRespuestaOk(t,'ASISTIRE').texto,/asistencia quedó confirmada/);
});

test('M07c tarjetas: presencial sin «Confirmar turno»; legacy sin cambios',()=>{
 const antes=av.accionTarjetaAviso(turnoPres(),T('2027-03-15T09:00:00-03:00'));
 assert.match(antes.texto,/12:00 del día anterior/);
 assert.doesNotMatch(antes.boton,/Confirmar/);
 assert.equal(av.accionTarjetaAviso(turnoPres(),T('2027-03-15T13:00:00-03:00')).boton,'Responder asistencia');
 assert.match(av.accionTarjetaAviso(turnoPres({asistencia_confirmada_en:'x'},{respondido:true,elegible:false,acciones:[]}),T('2027-03-15T13:00:00-03:00')).texto,/Ya confirmaste/);
 assert.equal(av.accionTarjetaAviso(turnoPres({requiere_aceptacion_paciente:true}),T('2027-03-15T13:00:00-03:00')).boton,'Ver nuevo horario');
 assert.equal(av.accionTarjetaAviso(turnoP(),T('2027-03-15T13:00:00-03:00')),null);
 assert.equal(av.tipoAviso({aviso_asistencia:{tipo:'OTRO',apertura:'x',cierre:'y'}}),null);
 assert.equal(estadoTurno(turnoPres()).label,'Reservado');
 assert.equal(estadoTurno(turnoPag()).label,'Confirmado · abonado');
 assert.equal(estadoTurno(turnoP({estado:'RESERVADO'})).label,'Reservado · falta confirmar');
 // El flujo legacy de «mañana» nunca toma turnos con aviso.
 const now=T('2027-03-15T13:00:00-03:00');
 assert.equal(turnoMananaSinRespuesta([turnoPres({estado:'CONFIRMADO'})],now),undefined);
 // El flujo legacy compara con la fecha LOCAL del equipo (contrato previo): ahora y turno se
 // arman como días locales consecutivos para que el caso valga en cualquier huso (p. ej. TZ=Asia/Tokyo).
 const ahoraLocal=new Date(2027,2,15,13,0,0).getTime();
 const mananaLocal=new Date(2027,2,16,10,0,0).toISOString();
 assert.equal(turnoMananaSinRespuesta([turnoPres({estado:'CONFIRMADO',fecha_hora_inicio:mananaLocal})],ahoraLocal),undefined);
 assert.equal(turnoMananaSinRespuesta([turnoPres({estado:'CONFIRMADO',fecha_hora_inicio:mananaLocal,aviso_asistencia:null})],ahoraLocal)?.id,41);
 assert.equal(turnoMananaSinRespuesta([turnoPres({estado:'CONFIRMADO',fecha_hora_inicio:new Date(2027,2,17,10,0,0).toISOString(),aviso_asistencia:null})],ahoraLocal),undefined);
});

test('M07c detalle: acciones por tipo de aviso con hora del servidor',async()=>{
 const src=await readFile(new URL('../src/app/turno/[id].tsx',import.meta.url),'utf8');
 // Reloj: desfase del servidor e instantes de refresco (apertura, cierre, 14:00:00).
 assert.match(src,/desfaseAvisos\(\[data\], Date\.now\(\)\)/);
 assert.match(src,/useAhoraTurnos\(instantes\)/);
 assert.match(src,/useRefrescoPorInstantes\(instantes/);
 assert.match(src,/const now = nowTelefono \+ desfase/);
 // /confirmar/ solo legacy o para aceptar la propuesta de secretaría; /asistencia/ solo legacy.
 assert.match(src,/\(tipoAvisoTurno === null \|\| pideAceptacion\)/);
 assert.match(src,/tipoAvisoTurno === null &&\s*turno\.estado === 'CONFIRMADO'/);
 // Presencial sin reprogramar en app; pagado nunca cancela y conserva el cambio permitido.
 assert.match(src,/!esPresencial &&\s*Boolean\(/);
 assert.match(src,/puedeReprogramarAhora\(turno, now\) \|\| \(esPagadoApp && puedeReagendarDesdeAviso\(turno, now\)\)/);
 assert.match(src,/!esPagadoApp && Boolean\(turno\?\.puede_cancelar\) && pideAceptacion/);
 // Respuesta presencial por el único POST compartido.
 assert.match(src,/enviarRespuestaAsistencia\(turno, respuesta, respuesta === 'NO_ASISTIRE'\)/);
 assert.equal((src.match(/'\/asistencia\/'|\/asistencia\/`/g)||[]).length,1);
});

test('M07c coordinación: varios turnos de a uno, sin repetir y nuevo horario vuelve a avisar',()=>{
 const co=av.crearCoordinadorAvisos();
 const now=T('2027-03-17T13:00:00-03:00');
 const a=turnoPres({id:1,fecha_hora_inicio:'2027-03-18T08:00:00-03:00'},{apertura:'2027-03-17T12:00:00-03:00',cierre:'2027-03-18T08:00:00-03:00'});
 const b=turnoPag({id:2});
 assert.equal(co.siguiente([a,b],now),null); // sin contexto no se avisa
 co.cambiarContexto('C1:7:paciente');
 const c1=co.siguiente([b,a],now);
 assert.equal(c1.turno.id,1);assert.equal(c1.clase,'PRESENCIAL');
 assert.equal(co.abrir(c1.clave),true);
 assert.equal(co.siguiente([a,b],now),null); // uno abierto: no se superponen
 assert.equal(co.abrir('otra'),false);
 co.cerrar(c1.clave);
 const c2=co.siguiente([a,b],now);
 assert.equal(c2.turno.id,2);assert.equal(c2.clase,'PAGADO_APP');
 co.abrir(c2.clave);co.cerrar(c2.clave);
 assert.equal(co.siguiente([a,b],now),null); // ya mostrados en esta sesión
 // Secretaría movió el horario: es otro aviso.
 const movido={...a,fecha_hora_inicio:'2027-03-18T08:30:00-03:00',aviso_asistencia:{...a.aviso_asistencia,cierre:'2027-03-18T08:30:00-03:00'}};
 assert.equal(co.siguiente([movido,b],now)?.turno.id,1);
 // Mismo instante con otro texto (10:00-03:00 = 13:00Z) no repite.
 const mismo={...a,fecha_hora_inicio:'2027-03-18T11:00:00Z'};
 assert.equal(co.siguiente([mismo,b],now),null);
 assert.equal(av.claveAviso('C',1,a,'P'),av.claveAviso('C',1,mismo,'P'));
 // Legacy (turno sin aviso) entra en la misma fila.
 const legacy=turnoP({id:9,fecha_hora_inicio:'2027-03-18T07:00:00-03:00'});
 assert.equal(co.siguiente([],now,legacy)?.clase,'LEGACY');
 assert.equal(co.siguiente([],now,turnoPres())?.clase,undefined); // con aviso nunca es legacy
});

test('M07c respuestas en vuelo: sin doble envío y descartadas al cambiar sesión, usuario o clínica',()=>{
 const co=av.crearCoordinadorAvisos();
 co.cambiarContexto('C1:7:paciente');
 const now=T('2027-03-15T13:00:00-03:00');
 const c=co.siguiente([turnoPres()],now);co.abrir(c.clave);
 const tk=co.iniciarRespuesta(c.clave);
 assert.ok(tk);assert.equal(co.iniciarRespuesta(c.clave),null); // doble toque
 co.cerrar(c.clave);
 assert.equal(co.ocupado(),true);
 assert.equal(co.siguiente([turnoPag()],T('2027-03-17T13:00:00-03:00')),null); // con envío en vuelo no hay otro emergente
 co.terminarRespuesta(tk);assert.equal(co.vigente(tk),true);
 const tk2=co.iniciarRespuesta('reintento');
 co.cambiarContexto('C2:7:paciente'); // otra clínica
 assert.equal(co.vigente(tk2),false);
 assert.equal(co.ocupado(),false);
 // En el nuevo contexto se vuelve a avisar (otra sesión) y una respuesta tardía no libera nada.
 assert.ok(co.siguiente([turnoPres()],now));
 co.terminarRespuesta(tk2);
 co.cambiarContexto('C2:8:paciente'); // otro usuario
 assert.notEqual(co.siguiente([turnoPres()],now)?.clave,c.clave);
 co.cambiarContexto('');
 assert.equal(co.iniciarRespuesta('x'),null); // sin sesión no se envía
});

test('M07c refresco: próximo instante, cruce en segundo plano y sin superponer pedidos',async()=>{
 assert.equal(av.proximoInstante([30,10,20],15),20);
 assert.equal(av.proximoInstante([10],10),null);
 assert.equal(av.cruzoInstante([100],50,100),true);
 assert.equal(av.cruzoInstante([100],100,200),false);
 let corriendo=0;let max=0;let llamadas=0;
 const lento=()=>new Promise((r)=>{corriendo++;llamadas++;max=Math.max(max,corriendo);setTimeout(()=>{corriendo--;r(llamadas);},5);});
 const co=av.crearCoalescedor();
 const run=()=>co(lento);
 const ps=[run(),run(),run(),run()];
 const res=await Promise.all(ps);
 assert.equal(max,1);assert.equal(llamadas,2); // uno en curso + uno al final
 assert.equal(res[0],1);assert.equal(res[3],2);
 await run();assert.equal(llamadas,3);
 // El encolado usa la función del último pedido (p. ej. tras cambiar de rol).
 let usada='';
 const a=co(async()=>{usada='a';await new Promise((r)=>setTimeout(r,5));});
 co(async()=>{usada='b';});const ult=co(async()=>{usada='c';});
 await a;await ult;assert.equal(usada,'c');
});

test('M07c notificaciones de pago: rutas fijas por tipo, id, institución, rol y capacidad',()=>{
 const pac={clinicCode:'C1',rol:'paciente',puedeVerificar:false};
 const ver={clinicCode:'C1',rol:'secretaria',puedeVerificar:true};
 const d=(tipo,extra={})=>({institucion:'C1',tipo,reserva_id:15,...extra});
 for(const tipo of ad.TIPOS_PAGO_PACIENTE) assert.deepEqual(ad.destinoNotificacion(d(tipo),pac),{tipo:'mis_pagos'});
 for(const tipo of ad.TIPOS_PAGO_VERIFICADOR) {
  assert.deepEqual(ad.destinoNotificacion(d(tipo),ver),{tipo:'verificacion'});
  assert.deepEqual(ad.destinoNotificacion(d(tipo),{...ver,rol:'medico'}),{tipo:'verificacion'});
  assert.equal(ad.destinoNotificacion(d(tipo),{...ver,puedeVerificar:false}),null);
  assert.equal(ad.destinoNotificacion(d(tipo),{...ver,rol:'paciente'}),null);
  assert.equal(ad.destinoNotificacion(d(tipo),{...ver,rol:'secretaria_lab'}),null);
 }
 // El paciente nunca abre la bandeja ni el verificador «Mis pagos».
 assert.equal(ad.destinoNotificacion(d('reserva_cbu_confirmada'),ver),null);
 // Otra institución, sin sesión o ids inválidos: se descarta.
 assert.equal(ad.destinoNotificacion(d('reserva_cbu_confirmada',{institucion:'C2'}),pac),null);
 assert.equal(ad.destinoNotificacion(d('reserva_cbu_confirmada'),{...pac,clinicCode:null}),null);
 for(const id of [0,-3,1.5,'01','abc','../x',null,{},'1/2',Number.MAX_SAFE_INTEGER+2]) {
  assert.equal(ad.destinoNotificacion(d('reserva_cbu_confirmada',{reserva_id:id}),pac),null);
 }
 assert.deepEqual(ad.destinoNotificacion(d('reserva_cbu_confirmada',{reserva_id:'15'}),pac),{tipo:'mis_pagos'});
 // Nunca se confía en rutas del payload ni se cae al turno con un tipo de pago.
 assert.deepEqual(ad.destinoNotificacion(d('reserva_cbu_correccion',{url:'https://evil',ruta:'/admin',turno_id:9}),pac),{tipo:'mis_pagos'});
 assert.equal(ad.destinoNotificacion(d('reserva_cbu_nuevo',{turno_id:9}),pac),null);
 assert.equal(ad.destinoNotificacion([],pac),null);
 assert.equal(ad.destinoNotificacion('x',pac),null);
});

test('M07c notificaciones de turnos previas conservan su destino; sin aperturas duplicadas',()=>{
 const pac={clinicCode:'C1',rol:'paciente',puedeVerificar:false};
 for(const tipo of ['asistencia_presencial','recordatorio_turno','laboratorio',undefined]) {
  assert.deepEqual(ad.destinoNotificacion({institucion:'C1',tipo,turno_id:12},pac),{tipo:'turno',turnoId:'12'});
 }
 assert.equal(ad.destinoNotificacion({institucion:'C2',tipo:'recordatorio_turno',turno_id:12},pac),null);
 assert.equal(ad.destinoNotificacion({institucion:'C1',tipo:'recordatorio_turno',turno_id:'../1'},pac),null);
 assert.equal(ad.esAvisoPago({tipo:'reserva_cbu_revision_pendiente'}),true);
 assert.equal(ad.esAvisoPago({tipo:'llamado_medico'}),false);
 // Arranque en frío + listener (misma notificación) o reingreso tras login/cambio de clínica.
 const reg=ad.crearRegistroAperturas(2);
 assert.equal(reg.primeraVez('n1'),true);assert.equal(reg.primeraVez('n1'),false);
 assert.equal(reg.primeraVez('n2'),true);assert.equal(reg.primeraVez('n3'),true);
 assert.equal(reg.primeraVez('n1'),true); // tope en memoria
 assert.equal(reg.primeraVez(''),true);
});

// ---------------------------------------------------------------------------
// TURNOS-M08d: llamados («Te están llamando» / «Ya voy») y llegada («Estoy en sala»).
// Red y relojes simulados; sin envíos reales.
// ---------------------------------------------------------------------------
const lc = await source('../src/lib/llamadoCoordinador.ts');
const es = await source('../src/lib/estoyEnSala.ts');
const flush = async () => { for (let i = 0; i < 5; i++) await new Promise((r) => setImmediate(r)); };
const ISO_A = '2026-12-21T10:00:00.123456-03:00';
const getA = (extra = {}) => ({activo:true,llegada_id:5,destino:'Consultorio 1',llamado_en:ISO_A,institucion:'C1',
 tipo:'llamado_medico',...extra});
const getB = (extra = {}) => ({activo:true,llegada_id:6,destino:'Ventanilla 2',llamado_en:'2026-12-21T10:05:00.000001-03:00',
 institucion:'C1',tipo:'llamado_medico',...extra});
function arnesLlamados(inst = 'C1') {
 const h = {gets:[],posts:[],mostradas:[],detenidas:0,epoca:0,ok:true,inst};
 h.c = lc.crearCoordinadorLlamados({
  consultar: () => new Promise((res, rej) => h.gets.push({res, rej})),
  confirmar: (cuerpo) => new Promise((res, rej) => h.posts.push({cuerpo, res, rej})),
  capturarVigencia: () => { const e = h.epoca; return () => h.ok && e === h.epoca; },
  institucion: () => h.inst,
  mostrar: (alerta, yaVoy) => h.mostradas.push({alerta, yaVoy}),
  detener: () => { h.detenidas++; },
 });
 h.responder = async (data) => { const g = h.gets.shift(); assert.ok(g, 'sin GET pendiente'); g.res(data); await flush(); };
 h.fallarGet = async (err) => { const g = h.gets.shift(); g.rej(err); await flush(); };
 h.pedir = async (origen = 'sondeo') => { void h.c.solicitar(origen); await flush(); };
 h.ultima = () => h.mostradas[h.mostradas.length - 1];
 return h;
}

test('M08d instante del llamado: -03:00 y Z al microsegundo; texto distinto no basta',()=>{
 assert.equal(lc.mismoInstante(ISO_A,'2026-12-21T13:00:00.123456Z'),true);
 assert.equal(lc.mismoInstante(ISO_A,'2026-12-21T13:00:00.123457Z'),false); // mismo ms, otro µs
 assert.equal(lc.mismoInstante('2026-12-21T13:00:00.123Z','2026-12-21T10:00:00.123000-03:00'),true);
 for (const malo of ['2026-12-21T10:00:00','2026-02-30T10:00:00Z','x',null,12,'2026-12-21T10:00:00.1234567Z']) {
  assert.equal(lc.instanteCanonico(malo),null);
 }
 assert.equal(lc.pushLlamadoDeOtraInstitucion({institucion:'c2'},'C1'),true);
 assert.equal(lc.pushLlamadoDeOtraInstitucion({institucion:'c1'},'C1'),false);
 assert.equal(lc.pushLlamadoDeOtraInstitucion({},'C1'),false);
});

test('M08d llamado: solo un GET autorizado alerta; «Ya voy» con ISO original e institución, nunca vacío',async()=>{
 const h = arnesLlamados();
 await h.pedir('push');
 assert.equal(h.mostradas.length,0); // el push solo pide consultar
 await h.responder(getA());
 assert.equal(h.mostradas.length,1);
 assert.equal(h.ultima().alerta.destino,'Consultorio 1'); // destino del GET
 h.ultima().yaVoy();
 assert.equal(h.posts.length,1);
 assert.deepEqual(h.posts[0].cuerpo,{llegada_id:5,llamado_en:ISO_A,institucion:'C1'});
 assert.equal(typeof h.posts[0].cuerpo.llamado_en,'string');
 h.ultima().yaVoy(); // doble toque: un solo POST
 assert.equal(h.posts.length,1);
 h.posts[0].res({ok:true});
 await flush();
 // Ventanilla sigue en LLAMADO: el mismo instante (en Z) queda silenciado en la sesión, también al volver al foco.
 await h.responder(getA({llamado_en:'2026-12-21T13:00:00.123456Z'}));
 await h.pedir('foco');
 await h.responder(getA());
 assert.equal(h.mostradas.length,1);
 assert.equal(h.c.alertaActiva(),false);
 // Un nuevo Llamar (diferencia subsegundo) vuelve a alertar.
 await h.pedir();
 await h.responder(getA({llamado_en:'2026-12-21T13:00:00.123457Z'}));
 assert.equal(h.mostradas.length,2);
});

test('M08d llamado de A invalidado por GET de otra institución, inválido, inactivo o sin autorización',async()=>{
 const casos = [
  async (h) => h.responder(getA({institucion:'C2'})),
  async (h) => h.responder(getA({llegada_id:undefined})),
  async (h) => h.responder(getA({llamado_en:'2026-12-21T10:00:00'})),
  async (h) => h.responder({activo:false}),
  async (h) => h.responder(null),
  async (h) => h.fallarGet({status:403}),
  async (h) => h.fallarGet({status:401}),
  async (h) => { h.ok = false; await h.responder(getA()); },
 ];
 for (const caso of casos) {
  const h = arnesLlamados();
  await h.pedir();
  await h.responder(getA());
  const viejo = h.ultima().yaVoy;
  const antes = h.detenidas;
  await h.pedir();
  await caso(h);
  assert.equal(h.c.alertaActiva(),false);
  assert.ok(h.detenidas > antes, 'corta sonido, vibración y aviso');
  viejo(); // el botón viejo ya no confirma nada
  assert.equal(h.posts.length,0);
 }
 // Fallo de red: se conserva la alerta y se reintenta después.
 const h = arnesLlamados();
 await h.pedir();
 await h.responder(getA());
 await h.pedir();
 await h.fallarGet(new Error('red'));
 assert.equal(h.c.alertaActiva(),true);
});

test('M08d institución vacía según el contrato: alerta válida y POST sin institución',async()=>{
 const h = arnesLlamados('C1');
 await h.pedir();
 await h.responder(getA({institucion:''}));
 h.ultima().yaVoy();
 assert.deepEqual(h.posts[0].cuerpo,{llegada_id:5,llamado_en:ISO_A});
 const h2 = arnesLlamados('');
 await h2.pedir();
 await h2.responder(getA());
 h2.ultima().yaVoy();
 assert.deepEqual(h2.posts[0].cuerpo,{llegada_id:5,llamado_en:ISO_A});
 assert.ok(Object.keys(h2.posts[0].cuerpo).length >= 2); // nunca vacío
});

test('M08d llamado nuevo con otro en pantalla: corta el anterior, un solo aviso y botón viejo inerte',async()=>{
 const h = arnesLlamados();
 await h.pedir();
 await h.responder(getA());
 const viejo = h.ultima().yaVoy;
 const antes = h.detenidas;
 await h.pedir();
 await h.responder(getB());
 assert.equal(h.mostradas.length,2);
 assert.ok(h.detenidas > antes);
 assert.equal(h.c.claveActual().startsWith('6:'),true);
 viejo();
 assert.equal(h.posts.length,0);
 h.ultima().yaVoy();
 assert.equal(h.posts[0].cuerpo.llegada_id,6);
 // B confirmado: el GET siguiente con B (ventanilla sigue en LLAMADO) no vuelve a alertar.
 h.posts[0].res({}); await flush();
 await h.responder(getB());
 assert.equal(h.c.alertaActiva(),false);
});

test('M08d sondeo, push y foco no solapan GET ni pierden un llamado nuevo',async()=>{
 const h = arnesLlamados();
 void h.c.solicitar('sondeo'); void h.c.solicitar('push'); void h.c.solicitar('foco');
 await flush();
 assert.equal(h.gets.length,1);
 await h.responder({activo:false}); // aviso antes de confirmar la transacción: el sondeo sigue vivo
 assert.equal(h.gets.length,1); // el pedido acumulado repite una sola vez
 await h.responder(getA());
 assert.equal(h.mostradas.length,1);
 assert.equal(h.gets.length,0);
});

test('M08d «Ya voy» fallido permite reintentar; 409 silencia ese llamado',async()=>{
 const h = arnesLlamados();
 await h.pedir();
 await h.responder(getA());
 h.ultima().yaVoy();
 h.posts[0].rej({status:503}); await flush();
 await h.responder(getA()); // reintento automático
 assert.equal(h.mostradas.length,2);
 h.ultima().yaVoy();
 assert.equal(h.posts.length,2);
 h.posts[1].rej({status:409}); await flush();
 await h.responder(getA());
 assert.equal(h.mostradas.length,2);
 assert.equal(h.c.alertaActiva(),false);
});

test('M08d cambio de sesión: GET atrasado descartado y el finally viejo no toca el POST nuevo',async()=>{
 const h = arnesLlamados();
 await h.pedir();
 h.c.reiniciar(); h.epoca++; // logout/login con el GET en vuelo
 await h.responder(getA());
 assert.equal(h.mostradas.length,0);
 await h.pedir();
 await h.responder(getA());
 h.ultima().yaVoy(); // POST 1 (sesión 1)
 h.c.reiniciar(); h.epoca++;
 await h.pedir();
 await h.responder(getA()); // misma clave en la sesión nueva
 assert.equal(h.mostradas.length,2);
 h.ultima().yaVoy(); // POST 2 (sesión 2)
 assert.equal(h.posts.length,2);
 h.posts[0].res({}); await flush(); // termina el POST viejo
 assert.equal(h.gets.length,0); // no dispara consultas en la sesión nueva
 await h.pedir();
 await h.responder(getA()); // POST 2 sigue en vuelo: no se vuelve a alertar
 assert.equal(h.mostradas.length,2);
 h.posts[1].res({}); await flush();
 await h.responder(getA());
 assert.equal(h.mostradas.length,2);
});

test('M08d integración: push en frío sin login no hace nada; sin POST vacío; Ajustes solo local',async()=>{
 const poll = await readFile(new URL('../src/lib/llamadoPoll.ts', import.meta.url),'utf8');
 const noti = await readFile(new URL('../src/lib/notifications.ts', import.meta.url),'utf8');
 const layout = await readFile(new URL('../src/app/_layout.tsx', import.meta.url),'utf8');
 const ajustes = await readFile(new URL('../src/app/ajustes.tsx', import.meta.url),'utf8');
 const sol = poll.slice(poll.indexOf('export function solicitarLlamado'), poll.indexOf('export function institucionLlamados'));
 assert.ok(sol.indexOf('if (!sesionActiva) return;') < sol.indexOf('coordinador.solicitar'));
 assert.equal((poll.match(/'POST'/g) || []).length,1);
 assert.ok(!/'POST',\s*\{\s*\}/.test(poll + layout));
 assert.match(noti,/shouldShowBanner: !llamado/);
 assert.match(noti,/shouldPlaySound: !llamado/);
 assert.match(noti,/shouldShowList: !llamado/);
 assert.ok(!/readResponse\(initial\)/.test(noti)); // arranque en frío: nada antes del login
 const iniciar = noti.slice(noti.indexOf('export function iniciarAlertaLlamado'), noti.indexOf('export function detenerAlertaLlamado'));
 assert.ok(!iniciar.includes('Alert.alert')); // aviso controlable, sin diálogos nativos apilados
 assert.ok(!/handleLlamadoForeground/.test(layout + ajustes + noti));
 assert.match(layout,/solicitarLlamado\('push', data\)/);
 assert.match(layout,/institucion: clinicCode/);
 const prueba = noti.slice(noti.indexOf('export function probarAlertaLocal'), noti.indexOf('export function pushUnavailableInExpoGo'));
 assert.ok(!/api\(|llamado-activo|onYaVoy|llamadoAlertActivo = /.test(prueba));
 assert.match(prueba,/if \(llamadoAlertActivo\) return false;/);
 assert.match(ajustes,/probarAlertaLocal\(\)/);
 assert.ok(!/llamado-activo|llamadoPoll/.test(ajustes));
});

// Llegada: hora del servidor, varias citas y medianoche argentina.
const recepcionM08 = (servidorAhora, items = [], extra = {}) => ({servidor_ahora:servidorAhora,turno_hoy_id:items[0]?.turno_id ?? null,
 puedo_estoy_en_sala:items.some((i) => i.puedo_estoy_en_sala),turnos_estoy_en_sala:items,estoy_en_sala:null,lab:null,...extra});
const itemM08 = (turno_id, extra = {}) => ({turno_id,tipo_actividad:'CONSULTA',en_ventana:true,puedo_estoy_en_sala:true,anunciado:false,
 en_curso:false,codigo_llamado:'',pagado_online:false,mensaje_pago:'',...extra});

function conZona(tz, fn) {
 const previa = process.env.TZ;
 process.env.TZ = tz;
 try { return fn(); } finally { if (previa === undefined) delete process.env.TZ; else process.env.TZ = previa; }
}

test('M08d llegada 23:45 → 00:00 → 00:30 (Argentina) con el teléfono en Tokio y reloj corrido',()=>conZona('Asia/Tokyo',()=>{
 const cita = {id:9,fecha_hora_inicio:'2026-12-22T00:30:00-03:00'};
 const atraso = 7 * 60 * 1000; // el teléfono atrasa 7 min
 // 23:45: /recepcion/hoy/ es del día argentino 21 y no lista la cita del 22.
 const r1 = recepcionM08('2026-12-21T23:45:00.000000-03:00');
 const tel1 = T('2026-12-21T23:45:00-03:00') - atraso;
 const d1 = es.desfaseRecepcion(r1, tel1);
 assert.equal(d1, atraso);
 assert.equal(es.puedeAnunciarse(r1, 9, cita.fecha_hora_inicio, tel1 + d1, tel1), false);
 // Se recarga al cruzar la medianoche argentina aunque no haya turnos ni cambie la revisión.
 assert.deepEqual(es.instantesLlegada(r1, d1), [T('2026-12-22T00:00:00-03:00') - atraso]);
 // 00:00: ventana_desde 23:30 del 21, pero abre recién al inicio del día de la cita.
 const item = itemM08(9,{ventana_desde:'2026-12-21T23:30:00-03:00',ventana_hasta:'2026-12-22T00:30:00-03:00'});
 const r2 = recepcionM08('2026-12-22T00:00:00.050000-03:00',[item]);
 assert.deepEqual(es.ventanaItem(item),{desde:T('2026-12-22T00:00:00-03:00'),hasta:T('2026-12-22T00:30:00-03:00')});
 const tel2 = T('2026-12-22T00:00:00.050-03:00') - atraso;
 const d2 = es.desfaseRecepcion(r2, tel2);
 assert.equal(es.puedeAnunciarse(r2, 9, cita.fecha_hora_inicio, tel2 + d2, tel2), true);
 assert.equal(es.puedeAnunciarse(r2, 9, cita.fecha_hora_inicio, T('2026-12-21T23:59:59-03:00'), tel2), false);
 assert.equal(es.puedeAnunciarse(r2, 9, cita.fecha_hora_inicio, T('2026-12-22T00:29:59.999-03:00'), tel2), true);
 // 00:30: cierra al alcanzar ventana_hasta, aunque el teléfono diga 00:23.
 assert.equal(es.puedeAnunciarse(r2, 9, cita.fecha_hora_inicio, T('2026-12-22T00:30:00-03:00'), tel2), false);
 const inst = es.instantesLlegada(r2, d2);
 assert.ok(inst.includes(T('2026-12-22T00:30:00-03:00') - atraso));
 assert.ok(inst.includes(T('2026-12-23T00:00:00-03:00') - atraso));
 // Fecha argentina, no la del teléfono (en Tokio ya es el 22).
 assert.equal(es.fechaAR(T('2026-12-21T22:30:00-03:00')),'2026-12-21');
 assert.equal(es.fechaARDeIso('2026-12-22T01:30:00Z'),'2026-12-21');
 assert.equal(es.fechaARDeIso('2026-12-22T03:00:00Z'),'2026-12-22');
}));

test('M08d llegada con varias citas: A anunciado, B elegible por id; ítem faltante no habilita',()=>{
 const ahora = '2026-12-21T09:40:00-03:00';
 const r = recepcionM08(ahora,[
  itemM08(10,{anunciado:true,puedo_estoy_en_sala:false,codigo_llamado:'A01'}),
  itemM08(11,{ventana_desde:'2026-12-21T09:00:00-03:00',ventana_hasta:'2026-12-21T10:00:00-03:00'}),
  itemM08(12,{en_curso:true,ventana_desde:'2026-12-21T09:00:00-03:00',ventana_hasta:'2026-12-21T10:00:00-03:00'}),
 ],{turno_hoy_id:11});
 const srv = T(ahora);
 assert.equal(es.puedeAnunciarse(r,10,'2026-12-21T09:30:00-03:00',srv,srv),false);
 assert.equal(es.puedeAnunciarse(r,11,'2026-12-21T10:00:00-03:00',srv,srv),true);
 assert.equal(es.puedeAnunciarse(r,12,'2026-12-21T10:00:00-03:00',srv,srv),false);
 assert.equal(es.puedeAnunciarse(r,13,'2026-12-21T10:00:00-03:00',srv,srv),false); // falta su ítem
 // Servidor viejo sin lista: solo con turno_hoy_id exacto.
 const viejo = {turno_hoy_id:11,puedo_estoy_en_sala:true,estoy_en_sala:null,lab:null};
 const local = new Date(2026,11,21,9,40).getTime();
 const inicio = new Date(2026,11,21,10,0).toISOString();
 assert.equal(es.puedeAnunciarse(viejo,11,inicio,local,local),true);
 assert.equal(es.puedeAnunciarse(viejo,10,inicio,local,local),false);
 assert.equal(es.puedeAnunciarse(null,11,inicio,local,local),false);
 // Lista sin `servidor_ahora` (servidor anterior a M08b): flujo previo con el reloj local.
 const previo = {...r, servidor_ahora:undefined};
 assert.equal(es.puedeAnunciarse(previo,11,inicio,0,local),true);
 assert.deepEqual(es.instantesLlegada(previo,0),[]);
});

test('M08d mensajes de llegada: pago online prevalece y conserva el código; sin datos cruzados ni en bloqueos',()=>{
 const MSG = 'Tu consulta ya está pagada: podés esperar en la sala sin hacer la fila de recepción.';
 const r = recepcionM08('2026-12-21T09:40:00-03:00',[
  itemM08(11,{pagado_online:true,mensaje_pago:MSG}),
  {turno_id:12,tipo_actividad:'CONSULTA',en_ventana:true,puedo_estoy_en_sala:false,anunciado:false,codigo_llamado:''}, // bloqueado
 ]);
 assert.deepEqual(es.pagoDeTurno(r,11),{pagadoOnline:true,mensajePago:MSG});
 assert.deepEqual(es.pagoDeTurno(r,12),{pagadoOnline:false,mensajePago:''});
 assert.deepEqual(es.pagoDeTurno(r,99),{pagadoOnline:false,mensajePago:''});
 assert.equal(es.textoLlegada({puede:false,esperaLlamado:true,codigo:'C07',mensajePago:MSG}),`${MSG} Tu código es C07.`);
 assert.equal(es.textoLlegada({puede:false,esperaLlamado:true,codigo:'C07',mensajePago:''}),'Ya estás anunciado · código C07. Esperá el llamado.');
 assert.equal(es.textoLlegada({puede:true,esperaLlamado:false,codigo:'',mensajePago:''}),'Cuando llegues a la clínica, tocá «Estoy en sala».');
 assert.equal(es.textoLlegada({puede:false,esperaLlamado:false,codigo:'',mensajePago:MSG}),null);
 const resp = {ok:true,modo:'turno',mensaje:'Acercate a ventanilla 2.',llegada_id:3,turno_id:11,codigo_llamado:'C07',
  tipo_actividad:'CONSULTA',pagado_online:true,mensaje_pago:MSG};
 assert.equal(es.textoRespuestaAnuncio(resp,11),`${MSG} Tu código es C07.`);
 assert.equal(es.textoRespuestaAnuncio({...resp,pagado_online:false,mensaje_pago:''},11),'Acercate a ventanilla 2. Tu código es C07.');
 assert.equal(es.textoRespuestaAnuncio({...resp,pagado_online:false,mensaje:'Tu código es C07. Esperá el llamado.'},11),
  'Tu código es C07. Esperá el llamado.');
 // Respuesta de otro turno: ni código ni pago.
 assert.equal(es.textoRespuestaAnuncio(resp,10),'Listo. Revisá el estado de tu turno.');
});

test('M08d pantallas: «Estoy en sala» siempre con turno_id explícito y sin emergente',async()=>{
 for (const ruta of ['../src/app/index.tsx','../src/app/turnos.tsx','../src/app/turno/[id].tsx','../src/app/estudios/index.tsx']) {
  const text = await readFile(new URL(ruta, import.meta.url),'utf8');
  assert.ok(!/estoy-en-sala\/',\s*'POST',\s*(\{\s*\}|proximoTurno \?)/.test(text), ruta);
  assert.match(text,/estoy-en-sala\/', 'POST', \{\s*turno_id: turnoId/, ruta);
  assert.match(text,/puedeAnunciarse\(/, ruta);
  assert.match(text,/textoRespuestaAnuncio\(data, turnoId\)/, ruta);
  assert.ok(!/enVentanaEstoyEnSala/.test(text), ruta);
  assert.match(text,/capturarVigenciaSesion\(\)/, ruta);
 }
});

// M08d · emergente de llegada en Inicio (lógica pura de estoyEnSala.ts).
const turnoLl = (id, inicio, extra = {}) => ({id,estado:'CONFIRMADO',fecha_hora_inicio:inicio,tipo:'CONSULTA',
 medico_nombre:`Médico ${id}`,...extra});
const ventanaLl = (desde, hasta, extra = {}) => ({ventana_desde:desde,ventana_hasta:hasta,...extra});
const CTX = 'CLIN:7:paciente';
// Identidades opacas de la sesión de la API (cambian en cada login/logout).
const SESION_API_1 = {nombre:'sesion-api-1'};
const SESION_API_2 = {nombre:'sesion-api-2'};

test('M08d emergente: prioridad llamado > asistencia > llegada; se retira sin descartarse y vuelve',()=>{
 assert.equal(es.emergenteVigente({llamado:true,asistencia:true,llegada:true}),'LLAMADO');
 assert.equal(es.emergenteVigente({llamado:false,asistencia:true,llegada:true}),'ASISTENCIA');
 assert.equal(es.emergenteVigente({llamado:false,asistencia:false,llegada:true}),'LLEGADA');
 assert.equal(es.emergenteVigente({llamado:false,asistencia:false,llegada:false}),null);
 const ahora = '2026-12-21T09:40:00-03:00';
 const turnos = [turnoLl(11,'2026-12-21T10:00:00-03:00')];
 const r = recepcionM08(ahora,[itemM08(11,ventanaLl('2026-12-21T09:00:00-03:00','2026-12-21T10:00:00-03:00'))]);
 const ll = es.crearAvisoLlegada();
 assert.equal(ll.evaluar(CTX, [], false), null); // sin sesión sincronizada no hay nada
 ll.sincronizar(CTX, SESION_API_1);
 const citas = es.citasParaAvisoLlegada(turnos, r, T(ahora), T(ahora), CTX, ll.sesion());
 assert.equal(citas.length, 1);
 const a = ll.evaluar(CTX, citas, false);
 assert.equal(a.turnoId, 11);
 assert.equal(a.hora, '10:00');
 // Llega un llamado (o un aviso de asistencia): se retira en el acto.
 assert.equal(ll.evaluar(CTX, citas, true), null);
 // Termina el llamado: la misma cita vuelve (no se contó como «Ahora no»).
 assert.equal(ll.evaluar(CTX, citas, false)?.clave, a.clave);
 // Con un llamado en pantalla no se puede enviar desde un botón viejo.
 assert.equal(ll.iniciarEnvio(a.clave, citas, true), null);
 assert.equal(ll.enviando(), false);
});

test('M08d emergente: no insiste por sondeo; «Ahora no» por sesión, cita e inicio; reprogramar reabre',()=>{
 const ahora = '2026-12-21T09:40:00-03:00';
 const rec = (inicio) => recepcionM08(ahora,[itemM08(11,ventanaLl('2026-12-21T09:00:00-03:00',inicio))]);
 const ll = es.crearAvisoLlegada();
 ll.sincronizar(CTX, SESION_API_1);
 const c1 = es.citasParaAvisoLlegada([turnoLl(11,'2026-12-21T10:00:00-03:00')], rec('2026-12-21T10:00:00-03:00'), T(ahora), T(ahora), CTX, ll.sesion());
 const v1 = ll.evaluar(CTX, c1, false);
 // Cada sondeo recalcula las citas: mismo objeto visible, no se reabre.
 const c1b = es.citasParaAvisoLlegada([turnoLl(11,'2026-12-21T10:00:00-03:00')], rec('2026-12-21T10:00:00-03:00'), T(ahora)+4000, T(ahora)+4000, CTX, ll.sesion());
 assert.equal(ll.evaluar(CTX, c1b, false), v1);
 ll.descartar(v1.clave);
 assert.equal(ll.evaluar(CTX, c1b, false), null);
 assert.equal(ll.evaluar(CTX, c1b, false), null); // foco/sondeo siguiente: sigue descartado
 // La misma cita con el inicio en otro huso (mismo instante) sigue descartada.
 assert.equal(es.claveLlegada(CTX, ll.sesion(), 11, '2026-12-21T13:00:00Z'), v1.clave);
 // Secretaría cambia el horario (otro inicio): es otra cita y vuelve a ofrecerse.
 const c2 = es.citasParaAvisoLlegada([turnoLl(11,'2026-12-21T10:15:00-03:00')], rec('2026-12-21T10:15:00-03:00'), T(ahora), T(ahora), CTX, ll.sesion());
 const v2 = ll.evaluar(CTX, c2, false);
 assert.ok(v2 && v2.clave !== v1.clave);
 assert.equal(v2.hora, '10:15');
 // Nueva sesión (logout/login, otra cuenta o clínica): olvida descartes y anula claves viejas.
 ll.descartar(v2.clave);
 ll.sincronizar('CLIN:8:paciente', SESION_API_1);
 assert.equal(ll.evaluar('CLIN:8:paciente', c2, false), null); // claves de la sesión anterior no valen
 const c3 = es.citasParaAvisoLlegada([turnoLl(11,'2026-12-21T10:15:00-03:00')], rec('2026-12-21T10:15:00-03:00'), T(ahora), T(ahora), 'CLIN:8:paciente', ll.sesion());
 assert.ok(ll.evaluar('CLIN:8:paciente', c3, false));
 assert.ok(!c3[0].clave.startsWith(CTX));
});

test('M08d emergente: caduca al cerrar la ventana, anunciarse, pasar a atención o cambiar la cita',()=>{
 const ahora = '2026-12-21T09:40:00-03:00';
 const item = itemM08(11,ventanaLl('2026-12-21T09:00:00-03:00','2026-12-21T10:00:00-03:00'));
 const turnos = [turnoLl(11,'2026-12-21T10:00:00-03:00')];
 const base = recepcionM08(ahora,[item]);
 const ll = es.crearAvisoLlegada();
 ll.sincronizar(CTX, SESION_API_1);
 const citas = (t, r, ms) => es.citasParaAvisoLlegada(t, r, ms, ms, CTX, ll.sesion());
 const v = ll.evaluar(CTX, citas(turnos, base, T(ahora)), false);
 assert.ok(v);
 // Ventana cerrada (10:00 del servidor): desaparece y su botón no envía.
 const cerrada = citas(turnos, base, T('2026-12-21T10:00:00-03:00'));
 assert.deepEqual(cerrada, []);
 assert.equal(ll.iniciarEnvio(v.clave, cerrada, false), null);
 assert.equal(ll.evaluar(CTX, cerrada, false), null);
 // Vuelve a ser elegible y se reabre; luego cada invalidación la retira antes de enviar.
 for (const [nombre, t, r] of [
  ['anunciada', turnos, recepcionM08(ahora,[{...item,anunciado:true,puedo_estoy_en_sala:false}])],
  ['en atención (ítem)', turnos, recepcionM08(ahora,[{...item,en_curso:true}])],
  ['en atención (turno)', [turnoLl(11,'2026-12-21T10:00:00-03:00',{estado_presentacion:'EN_ATENCION'})], base],
  ['realizado', [turnoLl(11,'2026-12-21T10:00:00-03:00',{estado:'REALIZADO'})], base],
  ['cancelado', [turnoLl(11,'2026-12-21T10:00:00-03:00',{estado:'CANCELADO'})], base],
  ['sin autorización (sin ítem)', turnos, recepcionM08(ahora,[])],
  ['sin recepción', turnos, null],
 ]) {
  const abierta = ll.evaluar(CTX, citas(turnos, base, T(ahora)), false);
  assert.ok(abierta, nombre);
  const nuevas = citas(t, r, T(ahora));
  assert.equal(ll.iniciarEnvio(abierta.clave, nuevas, false), null, nombre);
  assert.equal(ll.evaluar(CTX, nuevas, false), null, nombre);
 }
 // Sin contexto o sin sesión (sesión cerrada) no hay citas.
 assert.deepEqual(es.citasParaAvisoLlegada(turnos, base, T(ahora), T(ahora), '', 1), []);
 assert.deepEqual(es.citasParaAvisoLlegada(turnos, base, T(ahora), T(ahora), CTX, 0), []);
});

test('M08d emergente con varias citas: A anunciada no se duplica, B se ofrece con su id y luego C',async()=>{
 const ahora = '2026-12-21T09:40:00-03:00';
 const turnos = [
  turnoLl(12,'2026-12-21T10:20:00-03:00',{tipo:'ESTUDIO',estudio_nombre:'Ecografía',medico_nombre:'Médico X'}),
  turnoLl(10,'2026-12-21T09:30:00-03:00'),
  turnoLl(11,'2026-12-21T10:00:00-03:00'),
 ];
 const r = recepcionM08(ahora,[
  itemM08(10,{anunciado:true,puedo_estoy_en_sala:false,codigo_llamado:'A01'}),
  itemM08(11,ventanaLl('2026-12-21T09:00:00-03:00','2026-12-21T10:00:00-03:00')),
  itemM08(12,ventanaLl('2026-12-21T09:20:00-03:00','2026-12-21T10:20:00-03:00',{pagado_online:true,
   mensaje_pago:'Tu consulta ya está pagada.'})),
 ]);
 const ll = es.crearAvisoLlegada();
 ll.sincronizar(CTX, SESION_API_1);
 const citas = es.citasParaAvisoLlegada(turnos, r, T(ahora), T(ahora), CTX, ll.sesion());
 assert.deepEqual(citas.map((c) => c.turnoId), [11, 12]); // A (10) anunciada no aparece
 // Sin importes, CBU, mensajes de pago ni datos de otro paciente.
 assert.deepEqual(Object.keys(citas[1]).sort(), ['clave','etiqueta','hora','inicioIso','turnoId']);
 assert.equal(citas[1].etiqueta, 'Ecografía');
 assert.equal(citas[0].etiqueta, 'Consulta con Médico 11');
 const b = ll.evaluar(CTX, citas, false);
 assert.equal(b.turnoId, 11);
 // Envío de B: se reserva con SU id; mientras tanto no se abre otra ni se duplica el envío.
 const token = ll.iniciarEnvio(b.clave, citas, false);
 assert.equal(token.turnoId, 11);
 assert.equal(ll.iniciarEnvio(b.clave, citas, false), null);
 assert.equal(ll.evaluar(CTX, citas, false), b); // sigue la misma, sin abrir C encima
 ll.terminarEnvio(token);
 // B anunciada: el servidor la marca y se ofrece C (estudio), no B otra vez.
 const r2 = recepcionM08(ahora,[r.turnos_estoy_en_sala[0],{...r.turnos_estoy_en_sala[1],anunciado:true,puedo_estoy_en_sala:false},r.turnos_estoy_en_sala[2]]);
 const citas2 = es.citasParaAvisoLlegada(turnos, r2, T(ahora), T(ahora), CTX, ll.sesion());
 assert.equal(ll.evaluar(CTX, citas2, false)?.turnoId, 12);
 // Aun si el servidor tarda en marcarla, B no se repite tras un envío.
 const ll2 = es.crearAvisoLlegada();
 ll2.sincronizar(CTX, SESION_API_1);
 const cB = es.citasParaAvisoLlegada(turnos, r, T(ahora), T(ahora), CTX, ll2.sesion());
 const t2 = ll2.iniciarEnvio(ll2.evaluar(CTX, cB, false).clave, cB, false);
 ll2.terminarEnvio(t2);
 assert.equal(ll2.evaluar(CTX, cB, false)?.turnoId, 12);
 // Respuesta de un envío de otra sesión: ni vigente ni toca la nueva.
 const ll3 = es.crearAvisoLlegada();
 ll3.sincronizar(CTX, SESION_API_1);
 const c3 = es.citasParaAvisoLlegada(turnos, r, T(ahora), T(ahora), CTX, ll3.sesion());
 const t3 = ll3.iniciarEnvio(ll3.evaluar(CTX, c3, false).clave, c3, false);
 ll3.sincronizar('OTRA:1:paciente', SESION_API_1);
 assert.equal(ll3.vigente(t3), false);
 ll3.terminarEnvio(t3);
 assert.equal(ll3.enviando(), false);
});

test('M08d emergente con desfase: teléfono en Tokio y 7 min atrasado usa la ventana y hora argentinas',()=>conZona('Asia/Tokyo',()=>{
 const atraso = 7 * 60 * 1000;
 const turnos = [turnoLl(9,'2026-12-22T00:30:00-03:00')];
 const item = itemM08(9,ventanaLl('2026-12-21T23:30:00-03:00','2026-12-22T00:30:00-03:00'));
 const r = recepcionM08('2026-12-22T00:10:00-03:00',[item]);
 const tel = T('2026-12-22T00:10:00-03:00') - atraso;
 const d = es.desfaseRecepcion(r, tel);
 const ll = es.crearAvisoLlegada();
 ll.sincronizar(CTX, SESION_API_1);
 const c = es.citasParaAvisoLlegada(turnos, r, tel + d, tel, CTX, ll.sesion());
 assert.equal(c.length, 1);
 assert.equal(c[0].hora, '00:30'); // hora argentina, no la de Tokio
 // A las 00:30 del servidor (el teléfono dice 00:23) ya no se ofrece.
 const tel2 = T('2026-12-22T00:30:00-03:00') - atraso;
 assert.deepEqual(es.citasParaAvisoLlegada(turnos, r, tel2 + d, tel2, CTX, ll.sesion()), []);
 // 23:50 del 21 (antes del día de la cita): tampoco, aunque ventana_desde sea 23:30.
 const tel0 = T('2026-12-21T23:50:00-03:00') - atraso;
 assert.deepEqual(es.citasParaAvisoLlegada(turnos, r, tel0 + d, tel0, CTX, ll.sesion()), []);
}));

test('M08d resultado de llegada: turno exacto, sesión y día; nunca «esperá» en atención o realizado',()=>{
 const ahora = T('2026-12-21T09:40:00-03:00');
 const r = recepcionM08('2026-12-21T09:40:00-03:00',[itemM08(11,{anunciado:true,puedo_estoy_en_sala:false})],{lab:null});
 // Reloj determinista: desfase servidor − teléfono 0 y hora del teléfono explícita.
 const res = es.crearResultadoLlegada(11,'Estoy en sala','Tu código es C07. Esperá el llamado.',CTX,0,ahora);
 assert.equal(res.dia,'2026-12-21');
 const t11 = turnoLl(11,'2026-12-21T10:00:00-03:00');
 assert.equal(es.resultadoLlegadaVisible(res,CTX,ahora,[t11],r),true);
 // Otro turno en pantalla (A → B): no se arrastra.
 assert.equal(es.resultadoLlegadaVisible(res,CTX,ahora,[turnoLl(12,'2026-12-21T11:00:00-03:00')],r),false);
 // En atención (turno o ítem), realizado, cancelado o ausente: se limpia.
 assert.equal(es.resultadoLlegadaVisible(res,CTX,ahora,[{...t11,estado_presentacion:'EN_ATENCION'}],r),false);
 assert.equal(es.resultadoLlegadaVisible(res,CTX,ahora,[t11],recepcionM08('2026-12-21T09:40:00-03:00',[itemM08(11,{en_curso:true})])),false);
 for (const estado of ['REALIZADO','CANCELADO','NO_ASISTIO']) {
  assert.equal(es.resultadoLlegadaVisible(res,CTX,ahora,[{...t11,estado}],r),false,estado);
 }
 // Otra sesión/cuenta/clínica o sesión cerrada.
 assert.equal(es.resultadoLlegadaVisible(res,'OTRA:1:paciente',ahora,[t11],r),false);
 assert.equal(es.resultadoLlegadaVisible(res,'',ahora,[t11],r),false);
 // Medianoche argentina: el resultado de ayer no queda.
 assert.equal(es.resultadoLlegadaVisible(res,CTX,T('2026-12-22T00:00:00-03:00'),[t11],r),false);
 assert.equal(es.resultadoLlegadaVisible(res,CTX,T('2026-12-21T23:59:59-03:00'),[t11],r),true);
 // Laboratorio: sin turno, mientras siga en la fila.
 const lab = es.crearResultadoLlegada(null,'Laboratorio','Tu código es L03.',CTX,0,ahora);
 assert.equal(es.resultadoLlegadaVisible(lab,CTX,ahora,[],{...r,lab:{ok:true,codigo_llamado:'L03'}}),true);
 assert.equal(es.resultadoLlegadaVisible(lab,CTX,ahora,[],r),false);
 assert.equal(es.resultadoLlegadaVisible(null,CTX,ahora,[t11],r),false);
 // Día del servidor, no del teléfono: el teléfono atrasa 7 min a las 00:03 del 22 (marca 23:56 del 21).
 const atraso = 7 * 60 * 1000;
 const telAtrasado = T('2026-12-22T00:03:00-03:00') - atraso;
 const resSrv = es.crearResultadoLlegada(11,'Estoy en sala','Esperá el llamado.',CTX,atraso,telAtrasado);
 assert.equal(resSrv.dia,'2026-12-22');
 const labSrv = es.crearResultadoLlegada(null,'Laboratorio','Tu código es L03.',CTX,atraso,telAtrasado);
 assert.equal(labSrv.dia,'2026-12-22');
 // Resultado ligado a la sesión efectiva (prefijo): otra sesión con el mismo contexto no lo ve.
 const enSesion1 = es.crearResultadoLlegada(11,'Estoy en sala','Esperá el llamado.',es.prefijoSesionLlegada(CTX,1),0,ahora);
 assert.equal(es.resultadoLlegadaVisible(enSesion1,es.prefijoSesionLlegada(CTX,1),ahora,[t11],r),true);
 assert.equal(es.resultadoLlegadaVisible(enSesion1,es.prefijoSesionLlegada(CTX,3),ahora,[t11],r),false);
});

test('M08d aviso de asistencia tapado por un llamado: se olvida y vuelve a ofrecerse (sin botón viejo)',()=>{
 const co = av.crearCoordinadorAvisos();
 co.cambiarContexto(CTX);
 const manana = {id:5,estado:'CONFIRMADO',fecha_hora_inicio:'2026-12-22T10:00:00-03:00',medico_nombre:'X'};
 const c = co.siguiente([], T('2026-12-21T12:00:00-03:00'), manana);
 assert.equal(c.clase,'LEGACY');
 assert.ok(co.abrir(c.clave));
 assert.equal(co.hayActiva(), true);
 assert.equal(co.siguiente([], T('2026-12-21T12:00:00-03:00'), manana), null);
 // Llegó un llamado con el diálogo abierto: sus botones solo lo olvidan.
 co.olvidar(c.clave);
 assert.equal(co.hayActiva(), false);
 assert.equal(co.siguiente([], T('2026-12-21T12:00:00-03:00'), manana)?.clave, c.clave);
 // «Ahora no» (cerrar) sí queda recordado.
 assert.ok(co.abrir(c.clave));
 co.cerrar(c.clave);
 assert.equal(co.siguiente([], T('2026-12-21T12:00:00-03:00'), manana), null);
});

test('M08d Inicio: emergente de llegada coordinado con llamado y asistencia; detalle con vigencia por GET',async()=>{
 const home = await readFile(new URL('../src/app/index.tsx', import.meta.url),'utf8');
 assert.match(home,/emergenteVigente\(/);
 assert.match(home,/llegadas\.iniciarEnvio\(/);
 assert.match(home,/suscribirLlamado\(/);
 assert.match(home,/solicitarLlamado\('foco'\)/);
 assert.match(home,/coordinador\.olvidar\(/);
 assert.ok(!/estoy-en-sala\/',\s*'POST',\s*\{\s*\}/.test(home));
 const det = await readFile(new URL('../src/app/turno/[id].tsx', import.meta.url),'utf8');
 assert.match(det,/capturarVigenciaSesion\(\)/);
 assert.match(det,/if \(gen === loadGen\.current\) setLoading\(false\)/);
 assert.ok(!/!opts\?\.silent\) setLoading\(false\)/.test(det));
});

// M08d · revisión: ítem de otro horario del mismo id, envío desde el emergente y sesión efectiva.
test('M08d revisión: ítem de recepción de un horario anterior del mismo id no habilita a medianoche',()=>conZona('Asia/Tokyo',()=>{
 const turno = turnoLl(2,'2026-12-22T11:00:00-03:00');
 const viejo = itemM08(2,ventanaLl('2026-12-21T23:30:00-03:00','2026-12-22T00:30:00-03:00'));
 const r = recepcionM08('2026-12-22T00:00:00.050000-03:00',[viejo]);
 for (const srv of ['2026-12-22T00:00:00-03:00','2026-12-22T00:10:00-03:00','2026-12-22T00:29:59-03:00']) {
  assert.equal(es.puedeAnunciarse(r,2,turno.fecha_hora_inicio,T(srv),T(srv)),false,srv);
  assert.deepEqual(es.citasParaAvisoLlegada([turno],r,T(srv),T(srv),CTX,1),[],srv);
 }
 assert.equal(es.itemCoincideConInicio(viejo,turno.fecha_hora_inicio),false);
 assert.deepEqual(es.instantesLlegada(r,0).length,3); // se sigue recargando en sus bordes
 // Ítem del horario vigente: ventana_hasta = inicio real, en UTC o en -03:00.
 const nuevoZ = itemM08(2,ventanaLl('2026-12-22T13:00:00Z','2026-12-22T14:00:00Z'));
 const nuevoAR = itemM08(2,ventanaLl('2026-12-22T10:00:00-03:00','2026-12-22T11:00:00.000000-03:00'));
 for (const item of [nuevoZ, nuevoAR]) {
  const r2 = recepcionM08('2026-12-22T10:30:00-03:00',[item]);
  assert.equal(es.itemCoincideConInicio(item,turno.fecha_hora_inicio),true);
  assert.equal(es.itemCoincideConInicio(item,'2026-12-22T14:00:00Z'),true);
  assert.equal(es.puedeAnunciarse(r2,2,turno.fecha_hora_inicio,T('2026-12-22T10:30:00-03:00'),0),true);
  assert.equal(es.puedeAnunciarse(r2,2,'2026-12-22T14:00:00Z',T('2026-12-22T10:30:00-03:00'),0),true);
  // Al milisegundo: un segundo de diferencia ya es otro horario.
  assert.equal(es.puedeAnunciarse(r2,2,'2026-12-22T11:00:01-03:00',T('2026-12-22T10:30:00-03:00'),0),false);
 }
 assert.equal(es.itemCoincideConInicio({ventana_hasta:'no-iso'},turno.fecha_hora_inicio),false);
 assert.equal(es.itemCoincideConInicio(nuevoAR,'x'),false);
 // Servidor viejo (sin lista): compatibilidad con turno_hoy_id exacto, sin exigir ventana_hasta.
 const local = new Date(2026,11,22,10,40).getTime();
 const inicioLocal = new Date(2026,11,22,11,0).toISOString();
 assert.equal(es.puedeAnunciarse({turno_hoy_id:2,puedo_estoy_en_sala:true,estoy_en_sala:null,lab:null},2,inicioLocal,local,local),true);
 assert.equal(es.puedeAnunciarse({turno_hoy_id:3,puedo_estoy_en_sala:true,estoy_en_sala:null,lab:null},2,inicioLocal,local,local),false);
}));

test('M08d revisión: el POST del emergente exige carga nueva y completa, foco, sesión original y cita vigente',()=>{
 const ahora = T('2026-12-21T09:40:00-03:00');
 const turnos = [turnoLl(11,'2026-12-21T10:00:00-03:00'),turnoLl(12,'2026-12-21T10:20:00-03:00')];
 const items = [itemM08(11,ventanaLl('2026-12-21T09:00:00-03:00','2026-12-21T10:00:00-03:00')),
  itemM08(12,ventanaLl('2026-12-21T09:20:00-03:00','2026-12-21T10:20:00-03:00'))];
 const r = recepcionM08('2026-12-21T09:40:00-03:00',items);
 const ll = es.crearAvisoLlegada();
 const n = ll.sincronizar(CTX, SESION_API_1);
 const citas = es.citasParaAvisoLlegada(turnos,r,ahora,ahora,CTX,n);
 const v = ll.evaluar(CTX,citas,false);
 const token = ll.iniciarEnvio(v.clave,citas,false);
 assert.equal(token.turnoId,11);
 const pedidoMs = ahora;
 const carga = (extra = {}) => ({gen:5,sesion:n,ok:true,iniciadaMs:pedidoMs+10,turnos,recepcion:r,desfaseMs:0,...extra});
 const base = {token,aviso:ll,carga:carga(),ultimaGen:5,pedidoMs,telefonoMs:ahora+300,enFoco:true,sesionApiVigente:true,bloqueado:false};
 assert.equal(es.turnoParaEnvioLlegada(base),11);
 const casos = {
  'falló /turnos/ o /recepcion/hoy/': {carga:carga({ok:false})},
  'sin carga': {carga:null},
  'carga anterior al toque (datos viejos)': {carga:carga({iniciadaMs:pedidoMs-1})},
  'respuesta fuera de orden (no es la última)': {ultimaGen:6},
  'carga de otra sesión': {carga:carga({sesion:n+1})},
  'pantalla sin foco': {enFoco:false},
  'sesión de la API cambió': {sesionApiVigente:false},
  'llamado o aviso de asistencia': {bloqueado:true},
  'anunciada entre medio': {carga:carga({recepcion:recepcionM08('2026-12-21T09:40:00-03:00',[{...items[0],anunciado:true,puedo_estoy_en_sala:false},items[1]])})},
  'en atención': {carga:carga({recepcion:recepcionM08('2026-12-21T09:40:00-03:00',[{...items[0],en_curso:true},items[1]])})},
  'reprogramada (otro inicio, mismo id)': {carga:carga({turnos:[turnoLl(11,'2026-12-21T10:30:00-03:00'),turnos[1]],
   recepcion:recepcionM08('2026-12-21T09:40:00-03:00',[itemM08(11,ventanaLl('2026-12-21T09:30:00-03:00','2026-12-21T10:30:00-03:00')),items[1]])})},
  'ítem de otro horario del mismo id': {carga:carga({turnos:[turnoLl(11,'2026-12-21T10:30:00-03:00'),turnos[1]]})},
  // Teléfono 25 min atrasado: con la hora del servidor la ventana ya cerró (10:00).
  'ventana cerrada por hora del servidor': {carga:carga({desfaseMs:25*60*1000})},
 };
 for (const [nombre, cambio] of Object.entries(casos)) {
  assert.equal(es.turnoParaEnvioLlegada({...base,...cambio}),null,nombre);
 }
 // Demora: la carga tarda y el teléfono adelantado no cambia nada si el servidor sigue en ventana.
 assert.equal(es.turnoParaEnvioLlegada({...base,telefonoMs:ahora+60_000,carga:carga({desfaseMs:-60_000})}),11);
 // Cambio de sesión efectiva con el envío en vuelo: el token deja de valer.
 ll.sincronizar(CTX, SESION_API_2);
 assert.equal(es.turnoParaEnvioLlegada({...base,carga:carga({sesion:ll.sesion()})}),null);
 // Reintento: en la sesión nueva, otro toque sobre la cita vigente sí se envía (sin perder la otra cita).
 const n2 = ll.sesion();
 const citas2 = es.citasParaAvisoLlegada(turnos,r,ahora,ahora,CTX,n2);
 assert.deepEqual(citas2.map((c) => c.turnoId),[11,12]);
 const v2 = ll.evaluar(CTX,citas2,false);
 const token2 = ll.iniciarEnvio(v2.clave,citas2,false);
 assert.equal(es.turnoParaEnvioLlegada({...base,token:token2,carga:carga({sesion:n2})}),11);
 ll.terminarEnvio(token2);
 assert.equal(ll.evaluar(CTX,citas2,false)?.turnoId,12);
});

test('M08d revisión: A → B → A no revive el botón, los descartes ni el envío de la primera sesión',()=>{
 const ahora = T('2026-12-21T09:40:00-03:00');
 const turnos = [turnoLl(2,'2026-12-21T10:00:00-03:00'),turnoLl(3,'2026-12-21T10:20:00-03:00')];
 const r = recepcionM08('2026-12-21T09:40:00-03:00',[
  itemM08(2,ventanaLl('2026-12-21T09:00:00-03:00','2026-12-21T10:00:00-03:00')),
  itemM08(3,ventanaLl('2026-12-21T09:20:00-03:00','2026-12-21T10:20:00-03:00'))]);
 const A = 'A:1:paciente';
 const B = 'B:2:paciente';
 const ll = es.crearAvisoLlegada();
 const nA1 = ll.sincronizar(A, SESION_API_1);
 assert.equal(ll.sincronizar(A, SESION_API_1), nA1); // misma sesión: no se reinicia
 const citasA1 = es.citasParaAvisoLlegada(turnos,r,ahora,ahora,A,nA1);
 const vieja = ll.evaluar(A,citasA1,false);
 const tokenViejo = ll.iniciarEnvio(vieja.clave,citasA1,false);
 assert.ok(tokenViejo);
 ll.descartar(citasA1[1].clave); // «Ahora no» sobre otra cita en la sesión 1
 // Cambia a B y vuelve a A (mismo texto de contexto, mismo turno 2 e inicio).
 const nB = ll.sincronizar(B, SESION_API_1);
 assert.equal(ll.evaluar(A,citasA1,false), null); // render atrasado con el contexto viejo: nada
 const nA3 = ll.sincronizar(A, SESION_API_1);
 assert.ok(nB !== nA1 && nA3 !== nA1 && nA3 !== nB);
 const citasA3 = es.citasParaAvisoLlegada(turnos,r,ahora,ahora,A,nA3);
 assert.notEqual(citasA3[0].clave, vieja.clave);
 // El onPress viejo no obtiene token, ni con las citas nuevas ni con las viejas.
 assert.equal(ll.iniciarEnvio(vieja.clave,citasA3,false), null);
 assert.equal(ll.iniciarEnvio(vieja.clave,citasA1,false), null);
 // Lo pendiente de la sesión 1 no queda: no hay envío en curso y el token viejo no vale.
 assert.equal(ll.enviando(), false);
 assert.equal(ll.vigente(tokenViejo), false);
 const nueva = ll.evaluar(A,citasA3,false);
 assert.equal(nueva.turnoId, 2);
 // Terminar el envío viejo o descartar su clave no toca la sesión nueva.
 ll.terminarEnvio(tokenViejo);
 ll.descartar(vieja.clave);
 assert.equal(ll.evaluar(A,citasA3,false), nueva);
 assert.equal(ll.descartada(nueva.clave), false);
 // El descarte de la otra cita en la sesión 1 se olvidó: en la sesión nueva se vuelve a ofrecer.
 ll.descartar(nueva.clave);
 assert.equal(ll.evaluar(A,citasA3,false)?.turnoId, 3);
 // Citas calculadas con el número de otra sesión no se muestran.
 const ll2 = es.crearAvisoLlegada();
 ll2.sincronizar(A, SESION_API_1);
 assert.equal(ll2.evaluar(A, es.citasParaAvisoLlegada(turnos,r,ahora,ahora,A,ll2.sesion()+7), false), null);
});

test('M08d revisión: logout/login con la misma cuenta y clínica abre otra sesión efectiva',()=>{
 const ahora = T('2026-12-21T09:40:00-03:00');
 const turnos = [turnoLl(2,'2026-12-21T10:00:00-03:00')];
 const r = recepcionM08('2026-12-21T09:40:00-03:00',[itemM08(2,ventanaLl('2026-12-21T09:00:00-03:00','2026-12-21T10:00:00-03:00'))]);
 const ll = es.crearAvisoLlegada();
 const n1 = ll.sincronizar(CTX, SESION_API_1);
 const c1 = es.citasParaAvisoLlegada(turnos,r,ahora,ahora,CTX,n1);
 const v1 = ll.evaluar(CTX,c1,false);
 ll.descartar(v1.clave); // «Ahora no» en la sesión 1
 const t1 = {clave:v1.clave,turnoId:2,sesion:n1};
 // Logout: sin identidad no hay sesión ni citas.
 assert.equal(ll.sincronizar(CTX, null), 0);
 assert.equal(ll.evaluar(CTX,c1,false), null);
 assert.deepEqual(es.citasParaAvisoLlegada(turnos,r,ahora,ahora,CTX,ll.sesion()), []);
 // Login con el mismo usuario: otra identidad de la API → otra sesión, la cita se vuelve a ofrecer una vez.
 const n2 = ll.sincronizar(CTX, SESION_API_2);
 assert.ok(n2 > n1);
 const c2 = es.citasParaAvisoLlegada(turnos,r,ahora,ahora,CTX,n2);
 const v2 = ll.evaluar(CTX,c2,false);
 assert.ok(v2 && v2.clave !== v1.clave);
 assert.equal(ll.vigente(t1), false);
 assert.equal(ll.iniciarEnvio(v1.clave,c2,false), null);
 // Aunque el login no pase por logout visible (se reemplaza la identidad directo), también reinicia.
 const n3 = ll.sincronizar(CTX, SESION_API_1);
 assert.ok(n3 > n2);
 assert.equal(ll.evaluar(CTX,c2,false), null);
});

test('M08d revisión: Inicio sin mutar el coordinador en el render, carga atómica y Mis estudios con hora del servidor',async()=>{
 const home = await readFile(new URL('../src/app/index.tsx', import.meta.url),'utf8');
 assert.ok(!/useMemo\(\s*\(\)\s*=>\s*llegadas\./.test(home));
 // En el render solo se lee (previsualizar); evaluar/iniciarEnvio solo dentro de la acción del usuario.
 assert.match(home,/llegadas\.previsualizar\(contexto, citasLlegada, llegadaBloqueada\)/);
 const accion = home.slice(home.indexOf('const anunciarDesdeEmergente'), home.indexOf('const anuncioLab'));
 assert.match(accion,/llegadas\.evaluar\(contexto, citasAhora, bloqueado\(\)\);\s*token = llegadas\.iniciarEnvio\(/);
 assert.equal((home.match(/llegadas\.evaluar\(/g) || []).length, 1);
 assert.match(home,/llegadas\.sincronizar\(contexto, identidadSesionApi\(\)\)/);
 assert.match(home,/Promise\.allSettled\(tasks\)/);
 assert.ok(!/await Promise\.all\(tasks\)/.test(home));
 assert.match(home,/turnoParaEnvioLlegada\(\{/);
 assert.match(home,/setCargaLlegada\(ok \? carga : null\)/);
 assert.ok(!/llegadas\.cambiarContexto/.test(home));
 // Diálogo de asistencia abierto: sus botones exigen la sesión de la API con la que se abrió.
 assert.match(home,/const sesionAbierta = capturarVigenciaSesion\(\);/);
 assert.match(home,/coordinador\.contexto\(\) === ctxAbierto &&\s*sesionAbierta\(\)/);
 const est = await readFile(new URL('../src/app/estudios/index.tsx', import.meta.url),'utf8');
 assert.ok(!/Date\.now\(\) - 60_000/.test(est));
 assert.match(est,/getTime\(\) > ahoraLlegada - 60_000/);
 assert.match(est,/resultadoSesion\?\.vigente\(\)/);
});

test('M08d revisión: previsualizar no modifica el coordinador; sin evaluar previo no se reserva envío',()=>{
 const ahora = T('2026-12-21T09:40:00-03:00');
 const turnos = [turnoLl(11,'2026-12-21T10:00:00-03:00')];
 const r = recepcionM08('2026-12-21T09:40:00-03:00',[itemM08(11,ventanaLl('2026-12-21T09:00:00-03:00','2026-12-21T10:00:00-03:00'))]);
 const ll = es.crearAvisoLlegada();
 ll.sincronizar(CTX, SESION_API_1);
 const citas = es.citasParaAvisoLlegada(turnos,r,ahora,ahora,CTX,ll.sesion());
 const p = ll.previsualizar(CTX,citas,false);
 assert.equal(p.turnoId, 11);
 assert.equal(ll.previsualizar(CTX,citas,true), null);
 assert.equal(ll.previsualizar('OTRO:1:paciente',citas,false), null);
 // El render no fijó nada: un toque sin evaluar en la acción no obtiene envío.
 assert.equal(ll.iniciarEnvio(p.clave,citas,false), null);
 assert.equal(ll.evaluar(CTX,citas,false)?.clave, p.clave);
 assert.ok(ll.iniciarEnvio(p.clave,citas,false));
 // Durante el envío se sigue viendo la misma cita, y descartada ya no se previsualiza.
 assert.equal(ll.previsualizar(CTX,citas,false)?.clave, p.clave);
 ll.descartar(p.clave);
 assert.equal(ll.previsualizar(CTX,citas,false), null);
});

// M08d · prioridad VISUAL en Inicio: aviso de asistencia controlado por React que cede al llamado.
const ABIERTO_P = T('2027-03-15T13:00:00-03:00');
const preguntaPanel = (c, extra={}) => ({clase:'PREGUNTA',clave:c.clave,contexto:CTX,titulo:'Mañana tenés un turno',
 texto:'¿Vas a asistir?',botones:[{id:'si',texto:'Sí, asistiré'},{id:'no',texto:'No asistiré'},{id:'ahora_no',texto:'Ahora no'}],
 cancelar:'ahora_no',...extra});

test('M08d prioridad visual: el llamado retira la pregunta sin enviar, el botón viejo no actúa y se vuelve a ofrecer',()=>{
 const co = av.crearCoordinadorAvisos(); co.cambiarContexto(CTX);
 const pa = av.crearPanelAsistencia();
 const c = co.siguiente([turnoPres()], ABIERTO_P);
 assert.equal(c.clase,'PRESENCIAL');
 assert.ok(co.abrir(c.clave));
 const p1 = pa.mostrar(preguntaPanel(c));
 assert.equal(pa.actual().id, p1.id);
 // Llega el llamado validado: se retira (devuelve la clave para olvidarla) y no queda nada visible.
 const clave = pa.ceder();
 assert.equal(clave, c.clave);
 assert.equal(pa.actual(), null);
 co.olvidar(clave);
 assert.equal(co.hayActiva(), false);
 // «Sí, asistiré» tocado sobre el panel ya retirado: nada que ejecutar (sin POST).
 assert.equal(pa.tomar(p1.id, CTX, true), null);
 assert.equal(co.ocupado(), false); // el toque viejo no dejó ningún envío en vuelo
 // Al terminar el llamado se vuelve a ofrecer con datos nuevos (mismo turno y horario).
 const c2 = co.siguiente([turnoPres()], ABIERTO_P);
 assert.equal(c2?.clave, c.clave);
 assert.ok(co.abrir(c2.clave));
 // Un panel nuevo tiene otro id: el botón del primero sigue sin actuar.
 const p2 = pa.mostrar(preguntaPanel(c2));
 assert.notEqual(p2.id, p1.id);
 assert.equal(pa.tomar(p1.id, CTX, true), null);
 assert.equal(pa.actual().id, p2.id);
 // Quien lo descartó («Ahora no») no vuelve a verlo en la sesión.
 const t = pa.tomar(p2.id, CTX, true);
 assert.equal(t.tipo,'EJECUTAR'); assert.equal(t.panel.id, p2.id);
 co.cerrar(c2.clave);
 assert.equal(co.siguiente([turnoPres()], ABIERTO_P), null);
});

test('M08d prioridad visual: la segunda confirmación de «No asistiré» también cede y su botón queda inerte',()=>{
 const pa = av.crearPanelAsistencia();
 const c = {clave:`${CTX}|1|41|x|PRESENCIAL`,turno:turnoPres(),clase:'PRESENCIAL'};
 const conf = pa.mostrar(preguntaPanel(c,{clase:'CONFIRMACION',titulo:'¿Liberar el horario?',
  texto:av.textoConfirmarLiberacion(c.turno),botones:[{id:'liberar',texto:'Sí, liberar el horario'},{id:'volver',texto:'Volver'}],cancelar:'volver'}));
 assert.match(conf.texto,/horario queda libre/);
 assert.equal(pa.ceder(), c.clave);
 assert.equal(pa.tomar(conf.id, CTX, true), null);
 // Resultado (envío ya hecho): no se retira con el llamado; se muestra después.
 const res = pa.mostrar({clase:'RESULTADO',clave:c.clave,contexto:CTX,titulo:'¡Gracias!',texto:'ok',botones:[{id:'ok',texto:'Entendido'}],cancelar:'ok'});
 assert.equal(pa.ceder(), null);
 assert.equal(pa.actual().id, res.id);
 assert.equal(pa.revalidar(()=>false), null);
});

test('M08d prioridad visual: botón con llamado, otra sesión o clínica retira sin ejecutar; doble toque inerte',()=>{
 const pa = av.crearPanelAsistencia();
 const c = {clave:`${CTX}|1|41|x|PRESENCIAL`,turno:turnoPres(),clase:'PRESENCIAL'};
 const p = pa.mostrar(preguntaPanel(c));
 assert.deepEqual(pa.tomar(p.id, CTX, false), {tipo:'RETIRADO',clave:c.clave});
 assert.equal(pa.actual(), null);
 const p2 = pa.mostrar(preguntaPanel(c));
 assert.equal(pa.tomar(p2.id, 'OTRA:9:paciente', true).tipo, 'RETIRADO');
 const p3 = pa.mostrar(preguntaPanel(c));
 assert.equal(pa.tomar(p3.id, CTX, true).tipo, 'EJECUTAR');
 assert.equal(pa.tomar(p3.id, CTX, true), null);
 const p4 = pa.mostrar(preguntaPanel(c));
 pa.limpiar();
 assert.equal(pa.actual(), null);
 assert.equal(pa.tomar(p4.id, CTX, true), null);
});

test('M08d prioridad visual: el aviso caduca con datos nuevos (horario, ventana, respuesta, legacy)',()=>{
 const c = {clave:'k',turno:turnoPres(),clase:'PRESENCIAL'};
 assert.equal(av.candidatoVigente(c,[turnoPres()],ABIERTO_P), true);
 assert.equal(av.candidatoVigente(c,[turnoPres()],ABIERTO_P,null,'NO_ASISTIRE'), true);
 assert.equal(av.candidatoVigente(c,[turnoPres({},{acciones:['ASISTIRE']})],ABIERTO_P,null,'NO_ASISTIRE'), false);
 assert.equal(av.candidatoVigente(c,[turnoPres({fecha_hora_inicio:'2027-03-16T11:00:00-03:00'})],ABIERTO_P), false);
 assert.equal(av.candidatoVigente(c,[turnoPres()],T('2027-03-16T10:00:00-03:00')), false);
 assert.equal(av.candidatoVigente(c,[turnoPres({},{respondido:true})],ABIERTO_P), false);
 assert.equal(av.candidatoVigente(c,[],ABIERTO_P), false);
 // Misma hora con otra zona: mismo instante, sigue vigente.
 assert.equal(av.candidatoVigente(c,[turnoPres({fecha_hora_inicio:'2027-03-16T13:00:00Z'})],ABIERTO_P), true);
 const pag = {clave:'p',turno:turnoPag(),clase:'PAGADO_APP'};
 assert.equal(av.candidatoVigente(pag,[turnoPag()],T('2027-03-17T13:00:00-03:00')), true);
 assert.equal(av.candidatoVigente(pag,[turnoPag({estado:'CANCELADO'})],T('2027-03-17T13:00:00-03:00')), false);
 const manana = {id:5,estado:'CONFIRMADO',fecha_hora_inicio:'2026-12-22T10:00:00-03:00'};
 const leg = {clave:'l',turno:manana,clase:'LEGACY'};
 assert.equal(av.candidatoVigente(leg,[],0,manana), true);
 assert.equal(av.candidatoVigente(leg,[],0,null), false);
 // Panel abierto que caducó: revalidar lo retira y devuelve la clave para olvidarlo.
 const pa = av.crearPanelAsistencia();
 pa.mostrar(preguntaPanel(c));
 assert.equal(pa.revalidar(()=>true), null);
 assert.ok(pa.actual());
 assert.equal(pa.revalidar(()=>false), 'k');
 assert.equal(pa.actual(), null);
});

test('M08d prioridad visual: Inicio sin Alert nativo en el aviso automático; cede al llamado y revalida al volver',async()=>{
 const home = await readFile(new URL('../src/app/index.tsx', import.meta.url),'utf8');
 const preg = home.slice(home.indexOf('const preguntar = useCallback'), home.indexOf('preguntarRef.current = preguntar'));
 assert.ok(preg.length > 100);
 assert.ok(!/Alert\.alert\(/.test(preg));
 assert.ok(!/confirmarNoAsistire/.test(home));
 assert.match(preg,/textoConfirmarLiberacion\(t\)/);
 assert.match(preg,/clase: 'CONFIRMACION'/);
 const resp = home.slice(home.indexOf('const responderAviso'), home.indexOf('const responderDesdeTarjeta'));
 assert.ok(!/Alert\.alert\(/.test(resp));
 assert.match(resp,/mostrarResultado\(/);
 const legacy = home.slice(home.indexOf('const confirmarAsistenciaLegacy'), home.indexOf('const preguntarRef'));
 assert.ok(!/Alert\.alert\(/.test(legacy));
 assert.match(home,/<AnuncioSalaAsistencia panel=\{panelVisible\}/);
 assert.match(home,/esPaciente && enFoco && !llamadoVisible \? panelActual : null/);
 assert.match(home,/panel && panelCtl\.actual\(\)\?\.id === panel\.id \? panel : null/);
 const sub = home.slice(home.indexOf('suscribirLlamado((v)'), home.indexOf('suscribirLlamado((v)') + 700);
 assert.match(sub,/cederPanelRef\.current\(\)/);
 assert.match(sub,/actualizarYPreguntarRef\.current\(\)/);
 assert.match(home,/\|\| panelActual !== null/);
 assert.match(home,/panelCtl\.tomar\(panelId, coordinador\.contexto\(\), vigente\)/);
 const comp = await readFile(new URL('../src/components/AnuncioSalaAsistencia.tsx', import.meta.url),'utf8');
 assert.match(comp,/accessibilityRole="alert"/);
 assert.match(comp,/onRequestClose=\{\(\) => onBoton\(panel\.id, panel\.cancelar\)\}/);
 assert.ok(!/Alert\.alert/.test(comp));
});
