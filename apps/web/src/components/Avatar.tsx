import { initials } from '../lib/avatar';

/** Profile picture in a circle: the photo, else the user's initials. */
export function Avatar({ name, src, size = 32 }: { name: string | null | undefined; src: string | null; size?: number }) {
  return (
    <span className="avatar" style={{ width: size, height: size, fontSize: Math.round(size * 0.4) }} aria-hidden="true">
      {src ? <img src={src} alt="" width={size} height={size} /> : initials(name)}
    </span>
  );
}
