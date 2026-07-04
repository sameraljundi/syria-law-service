import adapterNode from '@sveltejs/adapter-node';
import adapterVercel from '@sveltejs/adapter-vercel';

const useVercel = process.env.VERCEL === '1';

/** @type {import('@sveltejs/kit').Config} */
const config = {
	kit: {
		adapter: useVercel ? adapterVercel() : adapterNode(),
		csrf: {
			checkOrigin: false
		}
	}
};

export default config;