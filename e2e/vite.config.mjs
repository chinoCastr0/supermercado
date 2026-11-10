import { defineConfig } from "vite";
import react from "@vitejs/plugin-react";
import { fileURLToPath } from "node:url";

export default defineConfig(({ command }) => {
  if (command !== "serve") throw new Error("The E2E identity cannot be built or published");
  return {
    envDir: false,
    plugins: [react()],
    resolve: { alias: { "@clerk/react": fileURLToPath(new URL("./clerk.jsx", import.meta.url)) } },
    define: { "import.meta.env.VITE_API_URL": JSON.stringify("/api"),
      "import.meta.env.VITE_CLERK_PUBLISHABLE_KEY": JSON.stringify("pk_test_e2e_fake") },
    server: { host: "127.0.0.1", port: 5199, strictPort: true,
      proxy: { "/api": { target: "http://127.0.0.1:8019", rewrite: path => path.replace(/^\/api/, "") } } },
  };
});
