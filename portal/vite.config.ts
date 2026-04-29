import { defineConfig } from "vite"
import react from "@vitejs/plugin-react"
import path from "path"

export default defineConfig({
    plugins: [react()],
    server: {
        port: 5173,
        host: "0.0.0.0",
        proxy: {
            "/api": "http://localhost:8081",
            "/assets": "http://localhost:8081",
        }
    },
    resolve: {
        alias: {
            "@": path.resolve(__dirname, "src"),
        },
    },
    build: {
        outDir: "../keycloak_integration/public/portal",
        emptyOutDir: true,
        target: "es2015",
    },
})
