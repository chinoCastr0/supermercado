import { useEffect, useRef, useState } from "react";

export function useOutOfView() {
  const ref = useRef<HTMLDivElement>(null);
  const [above, setAbove] = useState(false);
  useEffect(() => {
    // El observer evita ejecutar trabajo en cada evento de scroll.
    const observer = new IntersectionObserver(([entry]) => {
      setAbove(!entry.isIntersecting && entry.boundingClientRect.top < 0);
    });
    if (ref.current) observer.observe(ref.current);
    return () => observer.disconnect();
  }, []);
  return { ref, above };
}
