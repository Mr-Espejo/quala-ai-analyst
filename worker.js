import { DurableObject } from "cloudflare:workers";

const PORT = 8501;
const IDLE_TIMEOUT_MS = 10 * 60 * 1000;
const MODEL_SETTINGS = [
  "GEMINI_API_KEY",
  "GOOGLE_API_KEY",
  "KIE_API_KEY",
  "GEMINI_MODEL",
  "KIE_GEMINI_MODEL",
];

export class QualaChatContainer extends DurableObject {
  starting;

  async fetch(request) {
    this.starting ??= this.ready(new URL(request.url).hostname).finally(() => {
      this.starting = undefined;
    });
    await this.starting;

    const url = new URL(request.url);
    url.protocol = "http:";
    url.host = "container";
    const forwarded = new Request(url, request);
    forwarded.headers.delete("host");
    // Streamlit compares the WebSocket origin against the external hostname.
    forwarded.headers.set("x-forwarded-host", new URL(request.url).host);
    forwarded.headers.set("x-forwarded-proto", "https");
    return this.ctx.container.getTcpPort(PORT).fetch(forwarded);
  }

  async ready(hostname) {
    const container = this.ctx.container;
    if (!container.running) {
      const settings = MODEL_SETTINGS
        .filter(name => typeof this.env[name] === "string")
        .map(name => [name, this.env[name]]);
      container.start({
        image: container.images.base,
        instance: "basic",
        enableInternet: true,
        env: {
          ...Object.fromEntries(settings),
          STREAMLIT_BROWSER_SERVER_ADDRESS: hostname,
        },
      });
    }

    await container.setInactivityTimeout(IDLE_TIMEOUT_MS);
    const port = container.getTcpPort(PORT);
    for (let attempt = 0; attempt < 75; attempt++) {
      try {
        const response = await port.fetch("http://container/_stcore/health", {
          signal: AbortSignal.timeout(1000),
        });
        await response.body?.cancel();
        if (response.ok) return;
      } catch {
        // A new container needs time to open its HTTP port.
      }
      await scheduler.wait(500);
    }
    throw new Error("Streamlit did not become ready");
  }
}

export default {
  fetch(request, env) {
    return env.QUALACHAT.getByName("streamlit-v2").fetch(request);
  },
};
