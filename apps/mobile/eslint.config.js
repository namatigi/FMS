// ESLint (flat config), run with `npm run lint` (`expo lint`). Expo's base config: JSX, TypeScript,
// React hooks rules and platform globals / extensions.
const { defineConfig } = require('eslint/config');
const expoConfig = require('eslint-config-expo/flat');

module.exports = defineConfig([
  expoConfig,
  {
    ignores: ['dist/*', '.expo/*', 'android/*', 'ios/*', 'coverage/*'],
  },
  {
    // TypeScript already checks imported names; eslint-plugin-import cannot follow `export *` of
    // enums from .d.ts files (e.g. Notifications.AndroidImportance) and reports them wrongly.
    files: ['**/*.ts', '**/*.tsx'],
    rules: { 'import/namespace': 'off' },
  },
]);
