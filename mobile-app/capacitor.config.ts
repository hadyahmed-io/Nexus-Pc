import type { CapacitorConfig } from '@capacitor/cli';

const config: CapacitorConfig = {
  appId: 'com.nexuspc.remote',
  appName: 'NexusPC',
  webDir: 'dist',
  server: {
    androidScheme: 'http',
    cleartext: true,
    allowNavigation: ['*'],
  },
  android: {
    allowMixedContent: true,
    backgroundColor: '#07090E',
  },
  plugins: {
    StatusBar: {
      style: 'DARK',
      backgroundColor: '#07090E',
      overlaysWebView: false,
    },
  },
};

export default config;
