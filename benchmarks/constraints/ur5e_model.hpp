// UR5e dynamics with a 5 kg payload, and the motion of its tool point in world axes.
//
// The numbers are from ur5e.urdf in the vegam examples, flattened from the
// Universal Robots ROS 2 description (BSD 3-Clause, see ../NOTICE). A URDF has no motors, so
// their inertia is from the joint configuration of the UR simulator (URSim 5.26.3).
#pragma once
#include <Eigen/Geometry>
#include <array>

#include "robot_model.hpp"

namespace bench {

class Ur5e {
 public:
  static constexpr int kDof = 6;
  static constexpr double kPayload = 5;  // kg, at the tool point

  Ur5e() {
    struct Row {
      double xyz[3], rpy[3], mass, com[3], comRoll, inertia[6];
    };
    constexpr double pi = 3.14159265358979324, half = pi / 2;
    const Row rows[kDof] = {
        {{0, 0, 0.1625},
         {0, 0, 0},
         3.761,
         {0, -0.00193, -0.02561},
         half,
         {0.0070021, 7.3e-07, -1.053e-05, 0.00648091, 0.00049994, 0.00657286}},
        {{0, 0, 0},
         {half, 0, 0},
         8.058,
         {-0.2125, 0, 0.11336},
         0,
         {0.01505885, -5.4e-05, 5.63e-06, 0.33388086, -1.81e-06, 0.33247207}},
        {{-0.425, 0, 0},
         {0, 0, 0},
         2.846,
         {-0.2422, 0, 0.0265},
         0,
         {0.00399632, -1.365e-05, 0.00137272, 0.07879254, -6.6e-06, 0.0784851}},
        {{-0.3922, 0, 0.1333},
         {0, 0, 0},
         1.37,
         {0, -0.01634, -0.0018},
         half,
         {0.00165491, -2.82e-06, -4.38e-06, 0.00135962, 0.00010157, 0.00126279}},
        {{0, -0.0997, 0},
         {half, 0, 0},
         1.3,
         {0, 0.01634, -0.0018},
         -half,
         {0.00135617, -2.74e-06, 4.44e-06, 0.00127827, -5.048e-05, 0.00096614}},
        {{0, 0.0996, 0},
         {half, pi, pi},
         0.365,
         {0, 0, -0.001159},
         0,
         {0.00018694, 6e-08, -1.7e-07, 0.00018908, -9.2e-07, 0.00025756}},
    };
    using vegam_ext::Vec3;
    for (int i = 0; i < kDof; ++i) {
      const Row& r = rows[i];
      m_origin[i] = vegam_ext::Transform::fromXyzRpy(Vec3(r.xyz), Vec3(r.rpy));
      const auto link = vegam_ext::Inertia::fromCom(r.mass, Vec3(r.com),
                                                    vegam_ext::rpyToMatrix(Vec3(r.comRoll, 0, 0)),
                                                    vegam_ext::inertiaTensor(r.inertia));
      m_model.addJoint(vegam_ext::RobotModel::JointType::Revolute, m_origin[i], Vec3::UnitZ(),
                       &link);
    }
    m_model.setPayload(kPayload, Vec3::Zero(), vegam_ext::Mat3::Zero());
  }

  // Rated joint speed (rad/s) and torque (Nm).
  static Eigen::VectorXd velocityLimit() {
    return Eigen::VectorXd::Constant(kDof, 3.14159265358979324);
  }
  static Eigen::VectorXd effortLimit() {
    return (Eigen::VectorXd(kDof) << 150, 150, 150, 28, 28, 28).finished();
  }

  // Inertia of each motor seen at the joint (kg m^2): rotor inertia times the gear ratio squared.
  static Eigen::VectorXd motorInertia() {
    constexpr double kGearRatio = 101, kLarge = 1.8774e-4, kSmall = 2.0767e-5;
    return kGearRatio * kGearRatio *
           (Eigen::VectorXd(kDof) << kLarge, kLarge, kLarge, kSmall, kSmall, kSmall).finished();
  }

  // Joint torque that moves the links, the payload and the motors, without friction.
  Eigen::VectorXd torque(const Eigen::VectorXd& q, const Eigen::VectorXd& qd,
                         const Eigen::VectorXd& qdd) const {
    return m_model.inverseDynamics(q, qd, qdd) + m_motorInertia.cwiseProduct(qdd);
  }

  // Velocity, acceleration (Order 2) and jerk (Order 3) of the tool point. Derivatives above
  // `Order` are not read and may be null.
  template <int Order>
  Eigen::Vector3d toolMotion(const Eigen::VectorXd& q, const Eigen::VectorXd* qd,
                             const Eigen::VectorXd* qdd = nullptr,
                             const Eigen::VectorXd* qddd = nullptr) const {
    using V = Eigen::Vector3d;
    Eigen::Matrix3d R = Eigen::Matrix3d::Identity();
    V w = V::Zero(), dw = V::Zero(), ddw = V::Zero();  // angular velocity and its derivatives
    V v = V::Zero(), a = V::Zero(), j = V::Zero();
    for (int i = 0; i < kDof; ++i) {
      const V r = R * m_origin[i].p, wr = w.cross(r);
      v += wr;
      if constexpr (Order >= 2) {
        const V ar = dw.cross(r) + w.cross(wr);
        a += ar;
        if constexpr (Order >= 3) j += ddw.cross(r) + 2 * dw.cross(wr) + w.cross(ar);
      }
      const Eigen::Matrix3d frame = R * m_origin[i].R;
      const V z = frame.col(2);  // joint axis
      if constexpr (Order >= 2) {
        const V dz = w.cross(z);
        if constexpr (Order >= 3)
          ddw += (*qddd)[i] * z + 2 * (*qdd)[i] * dz + (*qd)[i] * (dw.cross(z) + w.cross(dz));
        dw += (*qdd)[i] * z + (*qd)[i] * dz;
      }
      w += (*qd)[i] * z;
      const double c = std::cos(q[i]), s = std::sin(q[i]);
      R.col(0) = c * frame.col(0) + s * frame.col(1);
      R.col(1) = c * frame.col(1) - s * frame.col(0);
      R.col(2) = z;
    }
    return Order == 1 ? v : Order == 2 ? a : j;  // the tool point is the origin of the last frame
  }

 private:
  vegam_ext::RobotModel m_model;
  Eigen::VectorXd m_motorInertia = motorInertia();
  std::array<vegam_ext::Transform, kDof> m_origin;
};

}  // namespace bench
