// Autolinking: módulos nativos que NO deben compilarse en la app.
//
// react-native-reanimated y react-native-worklets llegan como dependencias
// transitivas (peer deps opcionales de expo-router / @expo/ui / expo-modules-core).
// La app no los usa. Si se linkean, el import opcional que hace @expo/ui al
// arrancar inicializa worklets y crea un segundo runtime de JS (UI runtime),
// que ocupa memoria durante toda la sesión, además de sumar DEX y .so al bundle.
// Sin el módulo nativo, @expo/ui cae en su rama "worklets no disponible"
// (try/catch en optionalWorklets) y expo-modules-core omite la integración.
//
// Si en el futuro se usa reanimated o worklets, quitar estas entradas e
// instalarlos con `npx expo install`.
module.exports = {
  dependencies: {
    'react-native-reanimated': {
      platforms: { android: null, ios: null },
    },
    'react-native-worklets': {
      platforms: { android: null, ios: null },
    },
  },
};
