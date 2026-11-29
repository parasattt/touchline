"use client";

import {
  animate,
  domAnimation,
  LazyMotion,
  m,
  MotionConfig,
  useInView,
  useReducedMotion,
  type Transition,
} from "framer-motion";
import { useEffect, useRef, useState, type ReactNode } from "react";

export const motionTokens = {
  fast: 0.18,
  base: 0.32,
  slow: 0.5,
  easeOut: [0.22, 1, 0.36, 1] as const,
  springCard: {
    type: "spring",
    stiffness: 340,
    damping: 28,
    mass: 0.85,
  } satisfies Transition,
};

export function MotionProvider({ children }: { children: ReactNode }) {
  return (
    <LazyMotion features={domAnimation} strict>
      <MotionConfig reducedMotion="user">{children}</MotionConfig>
    </LazyMotion>
  );
}

export function FadeIn({
  children,
  className,
  delay = 0,
  immediate = false,
}: {
  children: ReactNode;
  className?: string;
  delay?: number;
  immediate?: boolean;
}) {
  if (immediate) {
    return <div className={className}>{children}</div>;
  }

  return (
    <m.div
      className={className}
      initial={{ opacity: 0, y: 12 }}
      whileInView={{ opacity: 1, y: 0 }}
      viewport={{ once: true, amount: "some" }}
      transition={{
        duration: motionTokens.base,
        delay,
        ease: motionTokens.easeOut,
      }}
    >
      {children}
    </m.div>
  );
}

export function StaggerList({
  children,
  className,
  immediate = false,
}: {
  children: ReactNode;
  className?: string;
  immediate?: boolean;
}) {
  if (immediate) {
    return <ul className={className}>{children}</ul>;
  }

  return (
    <m.ul
      className={className}
      initial="hidden"
      whileInView="visible"
      viewport={{ once: true, amount: "some" }}
      variants={{
        hidden: {},
        visible: {
          transition: {
            staggerChildren: 0.04,
          },
        },
      }}
    >
      {children}
    </m.ul>
  );
}

export function StaggerItem({
  children,
  className,
  immediate = false,
}: {
  children: ReactNode;
  className?: string;
  immediate?: boolean;
}) {
  if (immediate) {
    return <li className={className}>{children}</li>;
  }

  return (
    <m.li
      className={className}
      variants={{
        hidden: { opacity: 0, y: 10 },
        visible: {
          opacity: 1,
          y: 0,
          transition: {
            duration: motionTokens.base,
            ease: motionTokens.easeOut,
          },
        },
      }}
    >
      {children}
    </m.li>
  );
}

export function MotionCardFrame({
  children,
  className,
}: {
  children: ReactNode;
  className?: string;
}) {
  return (
    <m.div
      className={className}
      whileHover={{ y: -3 }}
      transition={motionTokens.springCard}
    >
      {children}
    </m.div>
  );
}

export function AnimatedScore({
  value,
  className,
  animateOnView = true,
}: {
  value: number;
  className?: string;
  animateOnView?: boolean;
}) {
  const ref = useRef<HTMLSpanElement>(null);
  const reduced = useReducedMotion();
  const inView = useInView(ref, { once: true, amount: "some" });
  const [display, setDisplay] = useState(value);
  const hasAnimatedRef = useRef(false);

  useEffect(() => {
    if (!animateOnView || reduced || !inView || hasAnimatedRef.current) {
      return;
    }
    hasAnimatedRef.current = true;
    if (value <= 0) return;

    const controls = animate(0, value, {
      duration: 0.42,
      ease: motionTokens.easeOut,
      onUpdate: (latest) => setDisplay(Math.round(latest)),
    });
    return () => controls.stop();
  }, [animateOnView, inView, reduced, value]);

  return (
    <span ref={ref} className={className}>
      {display}
    </span>
  );
}

export function AnimatedBarSegment({
  share,
  className,
  immediate = false,
}: {
  share: number;
  className?: string;
  immediate?: boolean;
}) {
  const clamped = Math.max(0, Math.min(100, share));

  if (immediate) {
    return (
      <span
        className={className}
        style={{ width: `${clamped}%` }}
        aria-hidden="true"
      />
    );
  }

  return (
    <m.span
      className={className}
      style={{ width: `${clamped}%` }}
      initial={{ scaleX: 0 }}
      whileInView={{ scaleX: 1 }}
      viewport={{ once: true, amount: "some" }}
      transition={{
        duration: motionTokens.slow,
        ease: motionTokens.easeOut,
      }}
      aria-hidden="true"
    />
  );
}
