import { setupWorker } from 'msw/browser';
import { setSocketFactory } from '../api/realtime';
import { handlers } from './handlers';
import { MockSocket } from './mockSocket';

export async function startMocks() {
  setSocketFactory((url) => new MockSocket(url));
  await setupWorker(...handlers).start({
    onUnhandledRequest: 'bypass',
    quiet: true,
  });
}
