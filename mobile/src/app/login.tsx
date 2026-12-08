import React, { useState } from 'react';
import { KeyboardAvoidingView, Platform, Pressable, View, Text } from 'react-native';
import { SafeAreaView } from 'react-native-safe-area-context';
import { router } from 'expo-router';
import { useSession } from '../lib/session';
import { Action, Body, Card, colors, ErrorText, Field, Page, Small, Title } from '../components/ui';

export default function Login() {
  const { login, changeClinic } = useSession();
  const [username, setUsername] = useState('');
  const [password, setPassword] = useState('');
  const [verPassword, setVerPassword] = useState(false);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');
  const submit = async () => {
    if (busy || !username.trim() || !password) return;
    setBusy(true);
    setError('');
    try {
      await login(username, password);
      setPassword('');
    } catch (e) {
      setError(e instanceof Error ? e.message : 'No se pudo iniciar sesión.');
    } finally {
      setBusy(false);
    }
  };
  return (
    <SafeAreaView style={{ flex: 1, backgroundColor: colors.bg }}>
      <KeyboardAvoidingView behavior={Platform.OS === 'ios' ? 'padding' : undefined} style={{ flex: 1 }}>
        <Page compactClinic={false}>
          <View style={{ paddingTop: 20, paddingBottom: 6, gap: 8 }}>
            <Text style={{ fontWeight: '900', fontSize: 15, color: colors.primary, letterSpacing: 3 }}>SYNESIS</Text>
            <Title>Tu clínica, a mano.</Title>
            <Body>Sacá turnos, mirá tus resultados y avisá cuando llegás.</Body>
          </View>
          <Card>
            <Field
              label="DNI o usuario"
              value={username}
              onChangeText={setUsername}
              autoCapitalize="none"
              autoCorrect={false}
              autoComplete="username"
              editable={!busy}
            />
            <Field
              label="Contraseña"
              value={password}
              onChangeText={setPassword}
              secureTextEntry={!verPassword}
              autoComplete="current-password"
              editable={!busy}
              onSubmitEditing={submit}
            />
            <Pressable accessibilityRole="checkbox" accessibilityState={{ checked: verPassword }} onPress={() => setVerPassword((v) => !v)}>
              <Text style={{ color: colors.primary, fontWeight: '600' }}>
                {verPassword ? 'Ocultar contraseña' : 'Mostrar contraseña'}
              </Text>
            </Pressable>
            <ErrorText text={error} />
            <Action title={busy ? 'Ingresando…' : 'Ingresar'} disabled={busy || !username.trim() || !password} onPress={submit} />
          </Card>
          <Card>
            <Text style={{ color: colors.ink, fontSize: 16, fontWeight: '700' }}>¿Primera vez?</Text>
            <Small>Si sos paciente y nunca te atendiste en la clínica, creá tu cuenta en un minuto.</Small>
            <Action secondary title="Crear cuenta de paciente" disabled={busy} onPress={() => router.push('/register')} />
          </Card>
          <Small>Médicos, secretaría y laboratorio ingresan con su usuario del sistema.</Small>
          <Action
            variant="ghost"
            title="Cambiar de clínica"
            disabled={busy}
            onPress={() => {
              void changeClinic().catch((e) => setError(e.message));
            }}
          />
        </Page>
      </KeyboardAvoidingView>
    </SafeAreaView>
  );
}
