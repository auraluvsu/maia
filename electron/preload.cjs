const { contextBridge, ipcRenderer } = require('electron')
contextBridge.exposeInMainWorld('aurora', {
  call: (method, params) => ipcRenderer.invoke('call', method, params),
  open: (url) => ipcRenderer.invoke('open', url),
  save: (name, text) => ipcRenderer.invoke('save', name, text),
  on: (fn) => { ipcRenderer.on('event', (_e, event, data) => fn(event, data)) },
})
