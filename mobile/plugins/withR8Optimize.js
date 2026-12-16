// Config plugin: usar las reglas "optimize" de R8 en release.
//
// El build.gradle que genera Expo usa getDefaultProguardFile("proguard-android.txt"),
// que incluye -dontoptimize: R8 solo elimina código no usado y ofusca, pero no
// optimiza (inlining, fusión de clases, eliminación de código muerto interno).
// Con AGP 8 la variante recomendada es proguard-android-optimize.txt.
// Necesario para que el DEX del app bundle quede por debajo de 10 MB (Play, 15/02/2027).
const { withAppBuildGradle } = require('expo/config-plugins');

const FROM = 'getDefaultProguardFile("proguard-android.txt")';
const TO = 'getDefaultProguardFile("proguard-android-optimize.txt")';

module.exports = function withR8Optimize(config) {
  return withAppBuildGradle(config, (cfg) => {
    const src = cfg.modResults.contents;
    if (src.includes(TO)) return cfg;
    if (!src.includes(FROM)) {
      throw new Error(
        'withR8Optimize: no se encontró proguard-android.txt en android/app/build.gradle; ' +
          'revisar la plantilla de Expo de este SDK.'
      );
    }
    cfg.modResults.contents = src.replace(FROM, TO);
    return cfg;
  });
};
