import { NextAuthOptions } from "next-auth";
import GoogleProvider from "next-auth/providers/google";

export function operatorAllowed(email: string) {
  return (process.env.APIS_OPERATOR_EMAILS || "").split(",").map(v => v.trim().toLowerCase()).filter(Boolean).includes(email.toLowerCase());
}

export const authOptions: NextAuthOptions = {
  providers: [GoogleProvider({ clientId: process.env.GOOGLE_CLIENT_ID || "", clientSecret: process.env.GOOGLE_CLIENT_SECRET || "" })],
  secret: process.env.NEXTAUTH_SECRET,
  pages: { signIn: "/login" },
  session: { strategy: "jwt", maxAge: 8 * 60 * 60 },
  callbacks: {
    async signIn({ user, profile }) {
      const verified = profile && "email_verified" in profile && profile.email_verified === true;
      return Boolean(process.env.NEXTAUTH_SECRET && process.env.NEXTAUTH_SECRET.length >= 32 &&
        process.env.GOOGLE_CLIENT_ID && process.env.GOOGLE_CLIENT_SECRET && verified && user.email && operatorAllowed(user.email));
    },
  },
};
