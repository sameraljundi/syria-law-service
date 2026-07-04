import { redirect } from '@sveltejs/kit';

export function load() {
    // Automatically redirect any visits to "/" straight to the "/en" dashboard
    throw redirect(302, '/en');
}