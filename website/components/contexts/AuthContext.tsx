"use client"

import React, { createContext, useContext, ReactNode, useCallback, useEffect, useState } from 'react';
import { useRouter } from 'next/navigation';
import { toast } from 'sonner';
import {
  login as loginRequest,
  register as registerRequest,
  logout as logoutRequest,
  fetchCurrentUser,
} from '@/lib/auth';
import { apiFetch, clearLegacyTokens } from '@/lib/api';

interface User {
  id: string;
  name: string;
  email: string;
}

interface AuthContextType {
  user: User | null;
  isLoading: boolean;
  login: (email: string, password: string, rememberMe: boolean) => Promise<void>;
  logout: () => Promise<void>;
  register: (name: string, email: string, password: string) => Promise<boolean>;
  updateProfile: (name: string) => Promise<void>;
  showAuthModal: (view?: 'signIn' | 'register' | 'editProfile') => void;
  hideAuthModal: () => void;
  authModalView: 'signIn' | 'register' | 'editProfile' | null;
  refetchSession: () => Promise<void>;
}

const AuthContext = createContext<AuthContextType | undefined>(undefined);

export const AuthProvider = ({ children }: { children: ReactNode }) => {
  const router = useRouter();
  const [authModalView, setAuthModalView] = useState<'signIn' | 'register' | 'editProfile' | null>(null);
  const [user, setUser] = useState<User | null>(null);
  const [isLoading, setIsLoading] = useState(true);

  const loadSession = useCallback((isCurrent: () => boolean = () => true) => {
    return fetchCurrentUser()
      .then((response) => { if (isCurrent()) setUser(response.user ?? null); })
      .catch(() => { if (isCurrent()) setUser(null); })
      .finally(() => { if (isCurrent()) setIsLoading(false); });
  }, []);

  useEffect(() => {
    let active = true;
    clearLegacyTokens();
    void loadSession(() => active);
    return () => { active = false; };
  }, [loadSession]);

  useEffect(() => {
    const expired = () => setUser(null);
    window.addEventListener('citeai:session-expired', expired);
    return () => window.removeEventListener('citeai:session-expired', expired);
  }, []);

  const login = async (email: string, password: string, rememberMe: boolean) => {
    try {
      const data = await loginRequest(email, password, rememberMe);
      setUser(data.user);
      toast.success("Signed in successfully!");
      setAuthModalView(null);
      router.push("/");
    } catch (error) {
      console.error('Login failed', error);
      toast.error(error instanceof Error ? error.message : 'Sign-in failed. Please retry.');
      throw error;
    }
  };

  const logout = async () => {
    try {
      await logoutRequest();
      setUser(null);
      toast.success("Signed out successfully!");
      router.push("/");
    } catch {
      toast.error("Could not sign out. Please retry.");
    }
  };

  const register = async (name: string, email: string, password: string): Promise<boolean> => {
    try {
      await registerRequest(name, email, password);
      toast.success("Account created! Please sign in.");
      return true;
    } catch (error) {
      console.error('Registration failed', error);
      toast.error(error instanceof Error ? error.message : "Registration failed");
      return false;
    }
  };

  const updateProfile = async (name: string) => {
    const response = await apiFetch<{ user: User }>('/api/auth/me', {
      method: 'PUT', body: JSON.stringify({ name }),
    });
    setUser(response.user);
    toast.success("Profile updated successfully!");
    setAuthModalView(null);
    await loadSession();
  };

  const showAuthModal = (view: 'signIn' | 'register' | 'editProfile' = 'signIn') => {
    setAuthModalView(view);
  };

  const hideAuthModal = () => setAuthModalView(null);

  return (
    <AuthContext.Provider
      value={{
        user,
        isLoading,
        login,
        logout,
        register,
        updateProfile,
        showAuthModal,
        hideAuthModal,
        authModalView,
        refetchSession: loadSession,
      }}
    >
      {children}
    </AuthContext.Provider>
  );
};

export const useAuth = () => {
  const context = useContext(AuthContext);
  if (context === undefined) {
    throw new Error('useAuth must be used within an AuthProvider');
  }
  return context;
};
