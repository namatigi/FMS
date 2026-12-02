import { Alert, Platform, type AlertButton } from 'react-native';

/**
 * Alert.alert, also in the web build. react-native-web's Alert.alert does nothing, so every
 * confirmation (sign out, acknowledge alert, change prices, ...) was a dead button in a browser.
 * On web: with an action button, the browser's confirm() runs the first non-cancel button on OK;
 * without one, alert() shows the message. On iOS and Android this is Alert.alert unchanged.
 */
export function showAlert(title: string, message?: string, buttons?: AlertButton[]): void {
  if (Platform.OS !== 'web') {
    Alert.alert(title, message, buttons);
    return;
  }
  const text = message ? `${title}\n\n${message}` : title;
  const action = buttons?.find((b) => b.style !== 'cancel');
  const cancel = buttons?.find((b) => b.style === 'cancel');
  if (!buttons || buttons.length <= 1 || !action) {
    globalThis.alert?.(text);
    (action ?? cancel)?.onPress?.();
    return;
  }
  if (globalThis.confirm?.(text)) action.onPress?.();
  else cancel?.onPress?.();
}
