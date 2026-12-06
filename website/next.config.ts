import type { NextConfig } from 'next';

const nextConfig: NextConfig = {
  typedRoutes: false,
  async rewrites() {
    const backend = (process.env.CITEAI_BACKEND_URL || 'http://127.0.0.1:8000').replace(/\/$/, '');
    return { beforeFiles: [{ source: '/api/:path*', destination: backend + '/api/:path*' }] };
  },
  // Prevent Next from crawling outside this directory
  outputFileTracingRoot: __dirname,
};

export default nextConfig;
