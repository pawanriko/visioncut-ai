import type { CapacitorConfig } from '@capacitor/cli';

const config: CapacitorConfig = {
  appId: 'ai.visioncut.app',
  appName: 'VisionCut AI',
  webDir: 'dist',
  server: {
    // Local UI is served from https://localhost inside the WebView.
    // API calls go to VITE_API_BASE_URL baked in at build time
    // (see .env.mobile.example). Add https://localhost to the backend's
    // CORS_ALLOWED_ORIGINS and CSRF_TRUSTED_ORIGINS for the deployed API.
    androidScheme: 'https',
  },
};

export default config;
