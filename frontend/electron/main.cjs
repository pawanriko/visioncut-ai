// VisionCut AI — Electron desktop shell (Windows .exe).
//
// Two modes:
//  1. Bundled UI (default): loads the local Vite build in dist/.
//     The frontend build must have VITE_API_BASE_URL baked in
//     (see .env.desktop.example) so /api calls reach the Django backend.
//  2. Remote UI: set VISIONCUT_SERVER_URL to load the hosted web app instead,
//     e.g.  $env:VISIONCUT_SERVER_URL="https://visioncut.example.com"; npm run desktop:dev
const { app, BrowserWindow, Menu, shell } = require('electron');
const path = require('path');

const SERVER_URL = (process.env.VISIONCUT_SERVER_URL || '').trim();

function createWindow() {
  const win = new BrowserWindow({
    width: 1360,
    height: 860,
    minWidth: 1024,
    minHeight: 640,
    autoHideMenuBar: true,
    title: 'VisionCut AI',
    webPreferences: {
      contextIsolation: true,
      nodeIntegration: false,
      sandbox: true,
    },
  });

  // Open external links (YouTube, downloads, docs) in the system browser.
  win.webContents.setWindowOpenHandler(({ url }) => {
    if (/^https?:\/\//i.test(url)) {
      shell.openExternal(url);
    }
    return { action: 'deny' };
  });

  if (SERVER_URL) {
    win.loadURL(SERVER_URL);
  } else {
    win.loadFile(path.join(__dirname, '..', 'dist', 'index.html'));
  }
  return win;
}

app.whenReady().then(() => {
  Menu.setApplicationMenu(null);
  createWindow();
  app.on('activate', () => {
    if (BrowserWindow.getAllWindows().length === 0) createWindow();
  });
});

app.on('window-all-closed', () => {
  if (process.platform !== 'darwin') app.quit();
});
