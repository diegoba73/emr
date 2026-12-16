import Logo from '../components/Logo';
import InstitutionalLogos from '../components/InstitutionalLogos';
import { esTemporadaNavidad } from '../components/GorroNavidad';
import GuirnaldaNavidad, { ALTO_GUIRNALDA } from '../components/GuirnaldaNavidad';
import React, { useState } from 'react';
import {
  Box,
  Paper,
  TextField,
  Button,
  Typography,
  Container,
  CircularProgress,
  InputAdornment,
  IconButton,
  Link as MuiLink,
  Divider,
} from '@mui/material';
import {
  Visibility,
  VisibilityOff,
  Login as LoginIcon,
  PhoneAndroid,
} from '@mui/icons-material';
import { useNavigate, useLocation, Link } from 'react-router-dom';
import { useForm } from 'react-hook-form';
import { yupResolver } from '@hookform/resolvers/yup';
import * as yup from 'yup';
import toast from 'react-hot-toast';
import { useData } from '../contexts/DataContext';
import { authService } from '../services/auth';
import { isPacienteRole } from '../utils/navLabels';
import { useThemeMode } from '../contexts/ThemeModeContext';
import ThemeModeToggle from '../components/ThemeModeToggle';
import { authPageSx, authThemeToggleSx } from '../theme/buildAppTheme';
import { consumeDemoPrefillUsername } from '../demo/demoStorage';
// Data URI inline: no pide /static/media (evita 403/caché de nginx).
import googlePlayBadge from '../assets/googlePlayBadgeDataUri';

/** Ficha pública de «SYNESIS EMR/LIMS» en Google Play. */
const GOOGLE_PLAY_URL =
  'https://play.google.com/store/apps/details?id=net.sytes.emr.synesismovil';

// Esquema de validación con Yup
const loginSchema = yup.object({
  username: yup
    .string()
    .transform((v) => (typeof v === 'string' ? v.trim() : v))
    .required('El DNI o usuario es requerido')
    .min(3, 'El DNI o usuario debe tener al menos 3 caracteres'),
  // Sin mínimo de longitud: no bloquear contraseñas legacy cortas en el cliente.
  password: yup.string().required('La contraseña es requerida'),
});

type LoginFormData = yup.InferType<typeof loginSchema>;

const isDemoMode = process.env.REACT_APP_DEMO_MODE === 'true';

const Login: React.FC = () => {
  const [showPassword, setShowPassword] = useState(false);
  const conGuirnalda = !isDemoMode && esTemporadaNavidad();
  const navigate = useNavigate();
  const location = useLocation();
  const { login } = useData();
  const { mode } = useThemeMode();

  const redirectAfterLogin = (() => {
    const from = (location.state as { from?: { pathname?: string } } | null)?.from?.pathname;
    if (from && from.startsWith('/') && !from.startsWith('//') && from !== '/login') {
      return from;
    }
    return null;
  })();

  const {
    register,
    handleSubmit,
    formState: { errors, isSubmitting },
  } = useForm<LoginFormData>({
    resolver: yupResolver(loginSchema),
    defaultValues: {
      username: consumeDemoPrefillUsername(),
      password: '',
    },
  });

  const onSubmit = async (data: LoginFormData) => {
    try {
      const username = (data.username || '').trim();
      await login({ username, password: data.password });
      toast.success('Inicio de sesión exitoso');
      const user = await authService.getCurrentUser();
      if (isPacienteRole(user)) {
        navigate('/portal', { replace: true });
        return;
      }
      navigate(redirectAfterLogin || '/dashboard', { replace: true });

    } catch (error: any) {
      const errorMessage =
        error.response?.data?.detail ||
        error.response?.data?.error ||
        error.message ||
        'Credenciales inválidas. Por favor, intente nuevamente.';
      toast.error(errorMessage);
    }
  };

  return (
    <Box sx={{ ...authPageSx(mode), ...(conGuirnalda && { pt: `${ALTO_GUIRNALDA + 8}px` }) }}>
      {conGuirnalda && <GuirnaldaNavidad />}
      <Box
        sx={[
          authThemeToggleSx,
          // Fondo opaco: sin esto el ícono se pierde entre las hojas.
          conGuirnalda && {
            '& .MuiIconButton-root, & .MuiIconButton-root:hover': { bgcolor: '#0B3B38' },
          },
        ]}
      >
        <ThemeModeToggle inverse />
      </Box>
      <Container maxWidth="sm">
        <Paper
          elevation={0}
          sx={{
            p: { xs: 2.5, sm: 4 },
            display: 'flex',
            flexDirection: 'column',
            alignItems: 'center',
            borderRadius: '16px',
            border: 1,
            borderColor: 'divider',
            boxShadow: '0 24px 48px -16px rgba(0, 0, 0, 0.35)',
          }}
        >
          {isDemoMode ? (
            <Box sx={{ mb: 3 }}><Logo demo size={150} /></Box>
          ) : (
            <Box sx={{ mb: 3, width: '100%', maxWidth: 420 }}>
              <InstitutionalLogos height={88} variant="login" />
            </Box>
          )}

          <Typography variant="h6" color="text.secondary" gutterBottom>
            Iniciar Sesión
          </Typography>

          <Box
            component="form"
            onSubmit={handleSubmit(onSubmit)}
            sx={{ width: '100%', mt: 3 }}
          >
            <TextField
              {...register('username')}
              fullWidth
              label="DNI / Usuario"
              margin="normal"
              autoComplete="username"
              autoFocus
              error={!!errors.username}
              helperText={errors.username?.message || 'Ingresa tu DNI o nombre de usuario'}
              disabled={isSubmitting}
            />

            <TextField
              {...register('password')}
              fullWidth
              label="Contraseña"
              type={showPassword ? 'text' : 'password'}
              margin="normal"
              autoComplete="current-password"
              error={!!errors.password}
              helperText={errors.password?.message}
              disabled={isSubmitting}
              InputProps={{
                endAdornment: (
                  <InputAdornment position="end">
                    <IconButton
                      aria-label="toggle password visibility"
                      onClick={() => setShowPassword(!showPassword)}
                      edge="end"
                      disabled={isSubmitting}
                    >
                      {showPassword ? <VisibilityOff /> : <Visibility />}
                    </IconButton>
                  </InputAdornment>
                ),
              }}
            />

            <Button
              type="submit"
              fullWidth
              variant="contained"
              sx={{ mt: 3, mb: 2, py: 1.25, fontWeight: 600 }}
              disabled={isSubmitting}
              startIcon={
                isSubmitting ? (
                  <CircularProgress size={20} color="inherit" />
                ) : (
                  <LoginIcon />
                )
              }
            >
              {isSubmitting ? 'Iniciando sesión...' : 'Ingresar'}
            </Button>

            <Button
              component={Link}
              to="/demo"
              fullWidth
              variant="outlined"
              sx={{ mb: 2, py: 1.25 }}
              disabled={isSubmitting}
            >
              Probar demo guiada
            </Button>

            <Box sx={{ textAlign: 'center', mt: 2 }}>
              <MuiLink
                component={Link}
                to="/register"
                variant="body2"
                sx={{ textDecoration: 'none' }}
              >
                ¿No tienes cuenta? Regístrate aquí
              </MuiLink>
            </Box>
          </Box>

          {!isDemoMode && (
            <>
              <Divider sx={{ width: '100%', my: 3 }} />
              <Box
                sx={{
                  width: '100%',
                  display: 'flex',
                  flexDirection: { xs: 'column', sm: 'row' },
                  alignItems: 'center',
                  gap: 2,
                  textAlign: { xs: 'center', sm: 'left' },
                }}
              >
                <Box
                  component="a"
                  href={GOOGLE_PLAY_URL}
                  target="_blank"
                  rel="noopener noreferrer"
                  sx={{ flexShrink: 0, lineHeight: 0, borderRadius: 1 }}
                >
                  <Box
                    component="img"
                    src={googlePlayBadge}
                    alt="Descargar SYNESIS EMR/LIMS en Google Play"
                    sx={{ width: 180, height: 'auto', display: 'block' }}
                  />
                </Box>
                <Box sx={{ flex: 1 }}>
                  <Typography
                    variant="subtitle2"
                    fontWeight={700}
                    sx={{
                      display: 'flex',
                      alignItems: 'center',
                      gap: 0.75,
                      justifyContent: { xs: 'center', sm: 'flex-start' },
                    }}
                  >
                    <PhoneAndroid fontSize="small" color="primary" />
                    Aplicación móvil
                  </Typography>
                  <Typography variant="body2" color="text.secondary" sx={{ mt: 0.5 }}>
                    Instalá <strong>SYNESIS EMR/LIMS</strong> en tu teléfono Android. Luego
                    abrí la app, ingresá el código de clínica <strong>ICPL</strong> o{' '}
                    <strong>CEHTA</strong> y utilizá las mismas credenciales de acceso.
                  </Typography>
                </Box>
              </Box>
            </>
          )}
        </Paper>
      </Container>
    </Box>
  );
};

export default Login;
