# Registered user upload authorization
Deploy this branch to a separate Render staging service first. Set SUPABASE_ANON_KEY to the
publishable/anon key in addition to the existing server-only service role key. Use a staging
Supabase project with the OMA registry preparation migration and test credentials/FTP destination;
never use production secrets in staging. Restrict ALLOWED_ORIGINS to trusted OMA origins.
Set the OMA preview's NEXT_PUBLIC_OMA_UPLOAD_API_URL to the staging upload API origin.

Both upload POST endpoints require a user JWT and a live active/linked/confirmed/password-ready
registry check. The existing service role is used for the existing write only after authorization.
The health endpoints remain public. The limits are 8MB per image and recognized file signatures;
these are not a full malware scanning or image decoding service.

Deploy the authenticated Next.js client and upload API together in the production cutover window,
otherwise legacy uploads will fail when authentication is enforced.
Test authorized and unauthorized requests and verify actual FTP/DB writes only on staging.
Review existing FTP transport and public image hosting separately; login does not make previously
published image URLs private. No production environment variables were changed by this branch.
