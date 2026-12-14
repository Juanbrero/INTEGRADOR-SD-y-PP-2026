# Frontend de StickerChain

La interfaz de React y Vite muestra el álbum, las billeteras, los sobres y los intercambios. Las solicitudes pasan al coordinador por `/proxy-api`. El coordinador valida la firma y el estado de las operaciones.

El inicio de la aplicación completa está en el [README principal](../README.md#ejecutar-en-local-con-docker-compose). Para trabajar solo en la interfaz, con el coordinador local escuchando en el puerto 8000, desde esta carpeta se ejecuta:

```bash
npm ci
npm run dev
npm run lint
npm run build
```

La imagen de despliegue sirve el sitio compilado con Nginx. `/healthz` comprueba que responde la web y `/proxy-api/status` informa el estado de los servicios.
