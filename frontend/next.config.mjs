/** @type {import('next').NextConfig} */
const nextConfig = {
  reactStrictMode: true,
  output: 'standalone',
  eslint: { ignoreDuringBuilds: true },

  webpack: (config, { dev }) => {
    // Inside Docker the source is a bind mount from the Windows host, and inotify events do not
    // cross that boundary — the dev server silently serves a stale build until the container is
    // restarted. Fall back to polling so edits are actually picked up. Dev only: polling costs a
    // little CPU and is meaningless in a production build.
    if (dev) {
      config.watchOptions = {
        poll: 1000,
        aggregateTimeout: 300,
        ignored: ['**/node_modules', '**/.next', '**/.git'],
      };
    }
    return config;
  },
};

export default nextConfig;
