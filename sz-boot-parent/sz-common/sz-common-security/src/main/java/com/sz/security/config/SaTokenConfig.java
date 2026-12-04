package com.sz.security.config;

import cn.dev33.satoken.jwt.StpLogicJwtForSimple;
import cn.dev33.satoken.stp.StpLogic;
import cn.dev33.satoken.stp.StpUtil;
import cn.dev33.satoken.strategy.SaAnnotationStrategy;
import com.sz.security.core.MySaCheckPermissionHandler;
import com.sz.security.core.interceptor.MySaInterceptor;
import com.sz.security.pojo.WhitelistProperties;
import com.sz.security.util.StpUserUtil;
import com.sz.security.util.StpUserTokenRedisUtil;
import lombok.RequiredArgsConstructor;
import lombok.extern.slf4j.Slf4j;
import org.springframework.context.annotation.Bean;
import org.springframework.context.annotation.Configuration;
import org.springframework.context.annotation.Primary;
import org.springframework.web.servlet.config.annotation.InterceptorRegistry;
import org.springframework.web.servlet.config.annotation.WebMvcConfigurer;

import java.util.ArrayList;

/**
 * @author sz
 * @since 2024/1/22 16:36
 */

@Slf4j
@Configuration
@RequiredArgsConstructor
public class SaTokenConfig implements WebMvcConfigurer {

    private final WhitelistProperties whitelistProperties;

    @Bean
    @Primary
    public StpLogic getStpLogicJwt() {
        return new StpLogicJwtForSimple();
    }

    @Bean
    public StpLogic getStpLogicUserJwt() {
        return StpUserUtil.getStpLogic();
    }

    /**
     * 注册 Sa-Token 路由拦截  */
    @Override
    public void addInterceptors(InterceptorRegistry registry) {
        // 注册自定义 @SaCheckPermission 注解Handler;
        SaAnnotationStrategy.instance.registerAnnotationHandler(new MySaCheckPermissionHandler());
        // 用户端 /client/** 及 /front/ 拦截
        registry.addInterceptor(new MySaInterceptor(handler -> {
                    StpUserUtil.checkLogin();
                    StpUserTokenRedisUtil.checkToken();
                }))
                .addPathPatterns("/client/**", "/**/front/**")
                .excludePathPatterns(
                        "/internal/agent/**",
                        "/error",
                        "/client/cs/sessions",
                        "/client/cs/sessions/*",
                        "/client/cs/sessions/*/messages",
                        "/client/cs/sessions/*/chat/stream")
                .excludePathPatterns(new ArrayList<>(whitelistProperties.getWhitelist()));
        // 管理端 拦截 (排除 /front/ 与 /internal/agent/**)
        registry.addInterceptor(new MySaInterceptor(handler -> StpUtil.checkLogin()))
                .addPathPatterns("/**")
                .excludePathPatterns("/client/**", "/**/front/**", "/internal/agent/**", "/error")
                .excludePathPatterns(new ArrayList<>(whitelistProperties.getWhitelist()));
    }
}
