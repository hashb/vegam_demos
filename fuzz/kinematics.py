"""Exact analytical serial-chain kinematics (up to jerk) and rigid-body dynamics.

Pure NumPy, deterministic, and picklable for multiprocessing workers.
No Pinocchio or external dynamics dependencies are required.
"""

from __future__ import annotations

import numpy as np


def _rodrigues(axis: np.ndarray, angle: float) -> np.ndarray:
    """Rotation matrix for a unit axis and angle [rad]."""
    kx, ky, kz = axis
    c = np.cos(angle)
    s = np.sin(angle)
    v = 1.0 - c
    return np.array(
        [
            [kx * kx * v + c, kx * ky * v - kz * s, kx * kz * v + ky * s],
            [ky * kx * v + kz * s, ky * ky * v + c, ky * kz * v - kx * s],
            [kz * kx * v - ky * s, kz * ky * v + kx * s, kz * kz * v + c],
        ],
        dtype=float,
    )


def _rpy_to_rot(rpy: tuple[float, float, float]) -> np.ndarray:
    r, p, y = rpy
    cr, sr = np.cos(r), np.sin(r)
    cp, sp = np.cos(p), np.sin(p)
    cy, sy = np.cos(y), np.sin(y)
    return np.array(
        [
            [cy * cp, cy * sp * sr - sy * cr, cy * sp * cr + sy * sr],
            [sy * cp, sy * sp * sr + cy * cr, sy * sp * cr - cy * sr],
            [-sp, cp * sr, cp * cr],
        ],
        dtype=float,
    )


def _cross(a: np.ndarray, b: np.ndarray) -> np.ndarray:
    return np.array(
        [
            a[1] * b[2] - a[2] * b[1],
            a[2] * b[0] - a[0] * b[2],
            a[0] * b[1] - a[1] * b[0],
        ],
        dtype=float,
    )


class SerialChainKinematics:
    """Exact recursive analytical FK and 1st/2nd/3rd order tool derivatives.

    For each joint i with fixed parent transform (xyz_i, rpy_i) and local
    revolute axis u_i, propagating world frame (R, p), angular velocity (w),
    angular acceleration (alpha), angular jerk (psi), and linear point
    derivatives (v, a, j):

        r_rel = R_parent @ xyz_i
        w_rel_v = w_p x r_rel
        w_rel_a = alpha_p x r_rel + w_p x w_rel_v
        w_rel_j = psi_p x r_rel + 2 (alpha_p x w_rel_v) + w_p x w_rel_a

        z = R_i @ u_i
        z_dot = w_p x z
        z_ddot = alpha_p x z + w_p x z_dot

        w_i = w_p + qd_i * z
        alpha_i = alpha_p + qdd_i * z + qd_i * z_dot
        psi_i = psi_p + qddd_i * z + 2 qdd_i * z_dot + qd_i * z_ddot
    """

    def __init__(
        self,
        name: str,
        joints: list[tuple[tuple[float, float, float], tuple[float, float, float], tuple[float, float, float]]],
        tool_xyz: tuple[float, float, float] = (0.0, 0.0, 0.12),
    ) -> None:
        self.name = name
        self.dof = len(joints)
        self._xyz = [np.asarray(xyz, dtype=float) for xyz, _, _ in joints]
        self._R_fixed = [_rpy_to_rot(rpy) for _, rpy, _ in joints]
        self._axes = []
        for _, _, ax in joints:
            u = np.asarray(ax, dtype=float)
            self._axes.append(u / np.linalg.norm(u))
        self._tool_xyz = np.asarray(tool_xyz, dtype=float)

    def tool_state(
        self,
        q: np.ndarray,
        qd: np.ndarray | None = None,
        qdd: np.ndarray | None = None,
        qddd: np.ndarray | None = None,
    ) -> tuple[np.ndarray, np.ndarray, np.ndarray, np.ndarray]:
        """Return (pos, vel, acc, jerk) of the tool point in world frame (each shape (3,))."""
        R = np.eye(3, dtype=float)
        p = np.zeros(3, dtype=float)
        w = np.zeros(3, dtype=float)
        alpha = np.zeros(3, dtype=float)
        psi = np.zeros(3, dtype=float)
        v = np.zeros(3, dtype=float)
        a = np.zeros(3, dtype=float)
        j = np.zeros(3, dtype=float)

        need_v = qd is not None
        need_a = qdd is not None
        need_j = qddd is not None

        for i in range(self.dof):
            r = R @ self._xyz[i]
            p = p + r
            if need_v:
                wr = _cross(w, r)
                v = v + wr
                if need_a:
                    ar = _cross(alpha, r) + _cross(w, wr)
                    a = a + ar
                    if need_j:
                        # d/dt(alpha x r + w x (w x r))
                        # = psi x r + alpha x (w x r) + alpha x (w x r) + w x (alpha x r + w x (w x r))
                        jr = _cross(psi, r) + 2.0 * _cross(alpha, wr) + _cross(w, ar)
                        j = j + jr

            R_pre = R @ self._R_fixed[i]
            z = R_pre @ self._axes[i]
            if need_v:
                qdi = float(qd[i])
                if need_a:
                    qddi = float(qdd[i])
                    zd = _cross(w, z)
                    if need_j:
                        qdddi = float(qddd[i])
                        zdd = _cross(alpha, z) + _cross(w, zd)
                        psi = psi + qdddi * z + 2.0 * qddi * zd + qdi * zdd
                    alpha = alpha + qddi * z + qdi * zd
                w = w + qdi * z
            R = R_pre @ _rodrigues(self._axes[i], float(q[i]))

        rt = R @ self._tool_xyz
        p = p + rt
        if need_v:
            wrt = _cross(w, rt)
            v = v + wrt
            if need_a:
                art = _cross(alpha, rt) + _cross(w, wrt)
                a = a + art
                if need_j:
                    jrt = _cross(psi, rt) + 2.0 * _cross(alpha, wrt) + _cross(w, art)
                    j = j + jrt
        return p, v, a, j

    def tool_pos(self, q: np.ndarray) -> np.ndarray:
        return self.tool_state(q)[0]

    def tool_vel(self, q: np.ndarray, qd: np.ndarray) -> np.ndarray:
        return self.tool_state(q, qd)[1]

    def tool_acc(self, q: np.ndarray, qd: np.ndarray, qdd: np.ndarray) -> np.ndarray:
        return self.tool_state(q, qd, qdd)[2]

    def tool_jerk(self, q: np.ndarray, qd: np.ndarray, qdd: np.ndarray, qddd: np.ndarray) -> np.ndarray:
        return self.tool_state(q, qd, qdd, qddd)[3]


def make_ur5_like_chain() -> SerialChainKinematics:
    """6-DOF UR5-like spatial arm."""
    return SerialChainKinematics(
        name="ur5_like_6dof",
        joints=[
            ((0.0, 0.0, 0.089159), (0.0, 0.0, 0.0), (0.0, 0.0, 1.0)),
            ((0.0, 0.13585, 0.0), (0.0, np.pi / 2, 0.0), (0.0, 1.0, 0.0)),
            ((-0.425, -0.1197, 0.0), (0.0, 0.0, 0.0), (0.0, 1.0, 0.0)),
            ((-0.39225, 0.0, 0.0), (0.0, np.pi / 2, 0.0), (0.0, 1.0, 0.0)),
            ((0.0, 0.093, 0.0), (0.0, 0.0, 0.0), (0.0, 0.0, 1.0)),
            ((0.0, 0.0, -0.09465), (0.0, 0.0, 0.0), (0.0, 1.0, 0.0)),
        ],
        tool_xyz=(0.0, 0.0823, 0.06),
    )


def make_fr3_like_chain() -> SerialChainKinematics:
    """7-DOF redundant FR3/Panda-like spatial arm."""
    return SerialChainKinematics(
        name="fr3_like_7dof",
        joints=[
            ((0.0, 0.0, 0.333), (0.0, 0.0, 0.0), (0.0, 0.0, 1.0)),
            ((0.0, 0.0, 0.0), (-np.pi / 2, 0.0, 0.0), (0.0, 0.0, 1.0)),
            ((0.0, -0.316, 0.0), (np.pi / 2, 0.0, 0.0), (0.0, 0.0, 1.0)),
            ((0.0825, 0.0, 0.0), (np.pi / 2, 0.0, 0.0), (0.0, 0.0, 1.0)),
            ((-0.0825, 0.384, 0.0), (-np.pi / 2, 0.0, 0.0), (0.0, 0.0, 1.0)),
            ((0.0, 0.0, 0.0), (np.pi / 2, 0.0, 0.0), (0.0, 0.0, 1.0)),
            ((0.088, 0.0, 0.0), (np.pi / 2, 0.0, 0.0), (0.0, 0.0, 1.0)),
        ],
        tool_xyz=(0.0, 0.0, 0.107),
    )


class PlanarArmDynamics:
    """Exact analytical rigid-body inverse dynamics and torque rate for 2-DOF / 3-DOF arms.

    Lagrangian formulation for uniform slender links moving in the vertical x-y plane
    with gravity ``g`` acting along ``-y``. Because we compute ``tau(q, qd, qdd)`` and
    ``tau_dot(q, qd, qdd, qddd)`` from closed-form expressions, there is zero
    finite-difference noise.
    """

    def __init__(self, dof: int = 2, g: float = 9.81) -> None:
        if dof not in (2, 3):
            raise ValueError(f"PlanarArmDynamics supports dof 2 or 3, got {dof}")
        self.dof = dof
        self.g = float(g)
        if dof == 2:
            self.m = np.array([2.4, 1.6], dtype=float)
            self.L = np.array([0.45, 0.40], dtype=float)
        else:
            self.m = np.array([2.2, 1.5, 0.9], dtype=float)
            self.L = np.array([0.40, 0.35, 0.25], dtype=float)
        self.lc = 0.5 * self.L
        self.I = (1.0 / 12.0) * self.m * self.L**2

    def _mass_and_bias(
        self, q: np.ndarray, qd: np.ndarray
    ) -> tuple[np.ndarray, np.ndarray, np.ndarray, np.ndarray, np.ndarray]:
        """Return (M, g_vec, M_dot, h, h_dot) where tau = M qdd + h + g_vec.

        Note: here we compute generalized torques directly via exact symbolic
        derivatives of the kinetic & potential energy for 2-DOF and 3-DOF.
        """
        n = self.dof
        # Absolute link angles theta_k = sum_{j<=k} q_j
        th = np.cumsum(q)
        thd = np.cumsum(qd)
        ct = np.cos(th)
        st = np.sin(th)
        L = self.L
        lc = self.lc
        m = self.m
        I_link = self.I

        # Joint-frame velocity Jacobians for COM of link k (planar x, y):
        # x_k = sum_{r<k} L_r cos(th_r) + lc_k cos(th_k)
        # y_k = sum_{r<k} L_r sin(th_r) + lc_k sin(th_k)
        M = np.zeros((n, n), dtype=float)
        g_vec = np.zeros(n, dtype=float)
        # Exact M[i, j] = sum_{k >= max(i,j)} (m_k (J_k[:,i] . J_k[:,j]) + I_k)
        # where d(pos_k)/dq_i = sum_{r=i}^{k} d_rk * (-sin(th_r), cos(th_r))
        # Use coefficients d_{k, r} = lc_k if r == k else L_r
        D = np.zeros((n, n), dtype=float)
        for k in range(n):
            for r in range(k):
                D[k, r] = L[r]
            D[k, k] = lc[k]

        for k in range(n):
            # dx/dq_i, dy/dq_i for i <= k
            jx = np.zeros(n, dtype=float)
            jy = np.zeros(n, dtype=float)
            for i in range(k + 1):
                jx[i] = -np.sum(D[k, i : k + 1] * st[i : k + 1])
                jy[i] = np.sum(D[k, i : k + 1] * ct[i : k + 1])
            J = np.vstack([jx, jy])  # (2, n)
            M += m[k] * (J.T @ J)
            # Rotational inertia affects all (i, j) with i, j <= k
            M[: k + 1, : k + 1] += I_link[k]
            g_vec += m[k] * self.g * jy
        return M, g_vec, D, th, thd

    def _eval_chain_tau(
        self, q: np.ndarray, qd: np.ndarray, qdd: np.ndarray, qddd: np.ndarray | None = None
    ) -> tuple[np.ndarray, np.ndarray]:
        """Exact recursive 2D Newton-Euler (with optional analytical time derivative)."""
        n = self.dof
        th = np.cumsum(q)
        thd = np.cumsum(qd)
        thdd = np.cumsum(qdd)
        ct, st = np.cos(th), np.sin(th)
        L, lc, m, I_link, g = self.L, self.lc, self.m, self.I, self.g

        # Forward pass: joint positions, COM accelerations (+ jerk if requested)
        px = np.zeros(n + 1, dtype=float)
        py = np.zeros(n + 1, dtype=float)
        ax_j = np.zeros(n + 1, dtype=float)
        ay_j = np.zeros(n + 1, dtype=float)
        ay_j[0] = g  # gravity upward base acceleration

        ax_c = np.zeros(n, dtype=float)
        ay_c = np.zeros(n, dtype=float)

        need_j = qddd is not None
        if need_j:
            thddd = np.cumsum(qddd)
            jx_j = np.zeros(n + 1, dtype=float)
            jy_j = np.zeros(n + 1, dtype=float)
            jx_c = np.zeros(n, dtype=float)
            jy_c = np.zeros(n, dtype=float)

        for k in range(n):
            c, s = ct[k], st[k]
            w = thd[k]
            al = thdd[k]
            px[k + 1] = px[k] + L[k] * c
            py[k + 1] = py[k] + L[k] * s
            # r_c = (lc c, lc s); r_c_dd = (-al s - w^2 c, al c - w^2 s) * lc
            ddx_u = -al * s - w * w * c
            ddy_u = al * c - w * w * s
            ax_c[k] = ax_j[k] + lc[k] * ddx_u
            ay_c[k] = ay_j[k] + lc[k] * ddy_u
            ax_j[k + 1] = ax_j[k] + L[k] * ddx_u
            ay_j[k + 1] = ay_j[k] + L[k] * ddy_u
            if need_j:
                ps = thddd[k]
                # d/dt(-al s - w^2 c) = -ps s - 3 al w c + w^3 s
                # d/dt( al c - w^2 s) =  ps c - 3 al w s - w^3 c
                dddx_u = -ps * s - 3.0 * al * w * c + (w**3) * s
                dddy_u = ps * c - 3.0 * al * w * s - (w**3) * c
                jx_c[k] = jx_j[k] + lc[k] * dddx_u
                jy_c[k] = jy_j[k] + lc[k] * dddy_u
                jx_j[k + 1] = jx_j[k] + L[k] * dddx_u
                jy_j[k + 1] = jy_j[k] + L[k] * dddy_u

        # Backward pass: force and torque equilibrium
        tau = np.zeros(n, dtype=float)
        fx_next = 0.0
        fy_next = 0.0
        tau_next = 0.0

        tau_dot = np.zeros(n, dtype=float)
        dfx_next = 0.0
        dfy_next = 0.0
        dtau_next = 0.0

        for k in range(n - 1, -1, -1):
            c, s = ct[k], st[k]
            w = thd[k]
            fx = fx_next + m[k] * ax_c[k]
            fy = fy_next + m[k] * ay_c[k]
            # Moment about joint k:
            # tau_k = tau_next + I_k thdd_k + (r_c x m a_c) + (r_L x f_next)
            # Note: joint torque balances inertia + downstream joint force f_next
            rx_c, ry_c = lc[k] * c, lc[k] * s
            rx_L, ry_L = L[k] * c, L[k] * s
            tk = (
                tau_next
                + I_link[k] * thdd[k]
                + (rx_c * (m[k] * ay_c[k]) - ry_c * (m[k] * ax_c[k]))
                + (rx_L * fy_next - ry_L * fx_next)
            )
            tau[k] = tk
            if need_j:
                ps = thddd[k]
                dfx = dfx_next + m[k] * jx_c[k]
                dfy = dfy_next + m[k] * jy_c[k]
                drx_c, dry_c = -lc[k] * s * w, lc[k] * c * w
                drx_L, dry_L = -L[k] * s * w, L[k] * c * w
                dtk = (
                    dtau_next
                    + I_link[k] * ps
                    + (drx_c * (m[k] * ay_c[k]) + rx_c * (m[k] * jy_c[k])
                       - dry_c * (m[k] * ax_c[k]) - ry_c * (m[k] * jx_c[k]))
                    + (drx_L * fy_next + rx_L * dfy_next
                       - dry_L * fx_next - ry_L * dfx_next)
                )
                tau_dot[k] = dtk
                dfx_next, dfy_next, dtau_next = dfx, dfy, dtk
            fx_next, fy_next, tau_next = fx, fy, tk

        return tau, tau_dot

    def inv_dyn(self, q: np.ndarray, qd: np.ndarray, qdd: np.ndarray) -> np.ndarray:
        return self._eval_chain_tau(q, qd, qdd)[0]

    def inv_dyn_dot(self, q: np.ndarray, qd: np.ndarray, qdd: np.ndarray, qddd: np.ndarray) -> np.ndarray:
        return self._eval_chain_tau(q, qd, qdd, qddd)[1]

    def gravity(self, q: np.ndarray) -> np.ndarray:
        z = np.zeros(self.dof, dtype=float)
        return self.inv_dyn(q, z, z)
