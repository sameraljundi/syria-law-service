import { writable } from 'svelte/store';
import { browser } from '$app/environment';

export const authUser = writable(null);
export const sessionToken = writable(null);

const API_URL = import.meta.env.VITE_API_URL
    || import.meta.env.VITE_PUBLIC_API_URL
    || 'http://localhost:8010';

// Initialize from local storage if running in browser
if (browser) {
    const savedToken = window.localStorage.getItem('sovereign_session_token');
    if (savedToken) {
        sessionToken.set(savedToken);
        restoreSession(savedToken);
    }

    sessionToken.subscribe(value => {
        if (value) {
            window.localStorage.setItem('sovereign_session_token', value);
        } else {
            window.localStorage.removeItem('sovereign_session_token');
        }
    });
}

export async function handleGoogleCallback(response) {
    const { credential } = response;
    
    try {
        const res = await fetch(`${API_URL}/api/auth/google`, {
            method: 'POST',
            headers: {
                'Content-Type': 'application/json'
            },
            body: JSON.stringify({ id_token: credential })
        });
        
        if (!res.ok) {
            throw new Error('Authentication failed on backend');
        }
        
        const data = await res.json();
        sessionToken.set(data.token);
        authUser.set(data.user);
        
        return data;
    } catch (error) {
        console.error("Login error:", error);
        throw error;
    }
}

export async function restoreSession(token) {
    try {
        const res = await fetch(`${API_URL}/api/auth/me`, {
            method: 'GET',
            headers: {
                'Authorization': `Bearer ${token}`
            }
        });
        
        if (res.ok) {
            const user = await res.json();
            authUser.set(user);
        } else {
            // Token invalid or expired
            sessionToken.set(null);
            authUser.set(null);
        }
    } catch (error) {
        console.error("Session restore error:", error);
    }
}

export function signOut() {
    sessionToken.set(null);
    authUser.set(null);
    fetch(`${API_URL}/api/auth/logout`, { method: 'POST' }).catch(() => {});
}
