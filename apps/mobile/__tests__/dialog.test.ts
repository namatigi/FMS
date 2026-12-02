import { Alert, Platform } from 'react-native';
import { showAlert } from '../src/lib/dialog';

// react-native-web's Alert.alert does nothing: in the web build every confirmation was a dead button.
describe('showAlert', () => {
  const os = Platform.OS;
  afterEach(() => {
    Platform.OS = os;
    jest.restoreAllMocks();
  });

  it('uses Alert.alert on a phone', () => {
    Platform.OS = 'android';
    const spy = jest.spyOn(Alert, 'alert').mockImplementation(() => undefined);
    const buttons = [{ text: 'Cancel', style: 'cancel' as const }, { text: 'Sign out', onPress: jest.fn() }];
    showAlert('Sign out?', 'Cached data will be cleared.', buttons);
    expect(spy).toHaveBeenCalledWith('Sign out?', 'Cached data will be cleared.', buttons);
  });

  it('asks the browser on web and runs the action only when confirmed', () => {
    Platform.OS = 'web';
    const confirm = jest.fn().mockReturnValueOnce(true).mockReturnValueOnce(false);
    (globalThis as { confirm?: unknown }).confirm = confirm;
    const act = jest.fn();
    const cancel = jest.fn();
    const buttons = [{ text: 'Cancel', style: 'cancel' as const, onPress: cancel }, { text: 'Acknowledge', onPress: act }];
    showAlert('Acknowledge alert?', 'Pump offline at Cairo Road', buttons);
    expect(confirm).toHaveBeenCalledWith('Acknowledge alert?\n\nPump offline at Cairo Road');
    expect(act).toHaveBeenCalledTimes(1);
    showAlert('Acknowledge alert?', 'Pump offline at Cairo Road', buttons);
    expect(act).toHaveBeenCalledTimes(1);
    expect(cancel).toHaveBeenCalledTimes(1);
  });

  it('shows a plain message on web when there is nothing to choose', () => {
    Platform.OS = 'web';
    const alert = jest.fn();
    (globalThis as { alert?: unknown }).alert = alert;
    showAlert('Could not acknowledge', 'Network error');
    expect(alert).toHaveBeenCalledWith('Could not acknowledge\n\nNetwork error');
  });
});
